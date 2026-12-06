"""Read the TunerStudio project definition (mainController.ini + tune).

Gives the dash and the logger exactly what TunerStudio itself would show:
every output channel, every gauge definition, and the [Datalog] column list.
"""
import math
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from ms_expr import ExprError, compile_expr

_TYPES = {'U08': ('B', 1), 'S08': ('b', 1), 'U16': ('H', 2), 'S16': ('h', 2),
          'U32': ('I', 4), 'S32': ('i', 4), 'F32': ('f', 4)}


def split_fields(text):
    """Split a value on commas outside quotes, braces and brackets."""
    out, cur, depth, quote = [], [], 0, False
    for ch in text:
        if ch == '"':
            quote = not quote
        elif not quote and ch in '{[(':
            depth += 1
        elif not quote and ch in '}])':
            depth -= 1
        if ch == ',' and not quote and depth == 0:
            out.append(''.join(cur).strip()); cur = []
        else:
            cur.append(ch)
    if cur or out:
        out.append(''.join(cur).strip())
    return out


def strip_comment(line):
    quote = False
    for i, ch in enumerate(line):
        if ch == '"':
            quote = not quote
        elif ch == ';' and not quote:
            return line[:i]
    return line


def unquote(s):
    s = s.strip()
    return s[1:-1] if len(s) >= 2 and s[0] == '"' and s[-1] == '"' else s


def decode_command(s):
    """INI command string -> bytes ('r\\$tsCanId\\x07%2o%2c' style)."""
    s = unquote(s).replace('\\$tsCanId', '\\x00').replace('$tsCanId', '\\x00')
    out, i = bytearray(), 0
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s) and s[i + 1] == 'x':
            out.append(int(s[i + 2:i + 4], 16)); i += 4
        elif s[i] == '%':                       # %2o / %2c placeholders filled by caller
            out += s[i:i + 3].encode(); i += 3
        else:
            out.append(ord(s[i])); i += 1
    return bytes(out)


class Channel:
    __slots__ = ('name', 'kind', 'fmt', 'size', 'offset', 'units', 'scale', 'translate', 'bits', 'expr', 'expr_text')

    def __init__(self, name, kind):
        self.name, self.kind = name, kind
        self.fmt = self.size = self.offset = self.bits = self.expr = self.expr_text = None
        self.units, self.scale, self.translate = '', 1.0, 0.0


class Gauge:
    __slots__ = ('name', 'channel', 'title', 'units', 'lo', 'hi', 'lo_danger', 'lo_warn', 'hi_warn', 'hi_danger',
                 'digits', 'category')

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}


class Definition:
    def __init__(self, ini_path, flags=(), tune_paths=(), forced_off=()):
        # Project settings (TunerStudio's ecuSettings) override the INI's own
        # #set/#unset defaults, exactly as TunerStudio applies them.
        self.flags = set(flags) | {'INI_VERSION_2'}
        self.forced = set(flags) | set(forced_off)
        self.signature = ''
        self.och_block_size = 0
        self.och_command = b'A'
        self.envelope = False
        self.channels = {}          # ordered: name -> Channel
        self.gauges = {}            # ordered: name -> Gauge
        self.datalog = []           # [(channel, label, fmt, enable_expr)]
        self.constants = {}         # tune constants used by expressions
        self._bit_options = {}      # constant name -> [option strings]
        self._parse(Path(ini_path))
        for p in tune_paths:
            self.load_tune(p)
        self._compile()

    # ------------------------------------------------------------ parsing
    def _lines(self, path):
        text = path.read_text(encoding='latin-1')
        stack = []                 # each: [active, taken]
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith('#'):
                parts = line.split()
                d = parts[0]
                arg = parts[1] if len(parts) > 1 else ''
                parent = all(a for a, _ in stack)
                if d == '#if':
                    v = arg in self.flags
                    stack.append([v, v])
                elif d == '#elif' and stack:
                    v = (not stack[-1][1]) and arg in self.flags
                    stack[-1][0] = v; stack[-1][1] = stack[-1][1] or v
                elif d == '#else' and stack:
                    stack[-1][0] = not stack[-1][1]; stack[-1][1] = True
                elif d == '#endif' and stack:
                    stack.pop()
                elif d == '#set' and parent and arg not in self.forced:
                    self.flags.add(arg)
                elif d == '#unset' and parent and arg not in self.forced:
                    self.flags.discard(arg)
                continue
            if all(a for a, _ in stack):
                yield raw

    def _parse(self, path):
        section, category = None, ''
        for raw in self._lines(path):
            line = strip_comment(raw).strip()
            if not line:
                continue
            if line.startswith('[') and line.endswith(']'):
                section = line[1:-1]
                continue
            if '=' not in line:
                continue
            key, val = (x.strip() for x in line.split('=', 1))
            if key == 'messageEnvelopeFormat':
                self.envelope = 'msEnvelope' in val
            elif section == 'MegaTune' and key == 'signature':
                self.signature = unquote(val)
            elif section == 'TunerStudio' and key == 'signature' and not self.signature:
                self.signature = unquote(val)
            elif section in ('Constants', 'PcVariables'):
                self._parse_constant(key, val)
            elif section == 'OutputChannels':
                self._parse_channel(key, val)
            elif section == 'GaugeConfigurations':
                if key == 'gaugeCategory':
                    category = unquote(val)
                else:
                    self._parse_gauge(key, val, category)
            elif section == 'Datalog' and key == 'entry':
                f = split_fields(val)
                if len(f) >= 4:
                    self.datalog.append((f[0], unquote(f[1]), unquote(f[3]), f[4].strip('{} ') if len(f) > 4 else ''))

    def _parse_constant(self, key, val):
        f = split_fields(val)
        if f and f[0] == 'bits':
            idx = next((i for i, x in enumerate(f) if x.startswith('[')), None)
            if idx is not None:
                self._bit_options[key] = [unquote(x) for x in f[idx + 1:]]
                self.constants.setdefault(key, 0.0)

    def _parse_channel(self, key, val):
        if key == 'ochBlockSize':
            self.och_block_size = int(float(split_fields(val)[0])); return
        if key == 'ochGetCommand':
            self.och_command = decode_command(val); return
        f = split_fields(val)
        if not f:
            return
        if f[0].startswith('{'):
            ch = Channel(key, 'expr')
            ch.expr_text = f[0].strip('{} ')
            ch.units = unquote(f[1]) if len(f) > 1 else ''
        elif f[0] in ('scalar', 'bits') and len(f) >= 3 and f[1] in _TYPES:
            ch = Channel(key, f[0])
            ch.fmt, ch.size = _TYPES[f[1]]
            try:
                ch.offset = int(float(f[2]))
            except ValueError:
                return
            if f[0] == 'bits':
                m = re.match(r'\[(\d+):(\d+)\]', f[3] if len(f) > 3 else '')
                ch.bits = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
            else:
                ch.units = unquote(f[3]) if len(f) > 3 and f[3].startswith('"') else ''
                ch.scale = f[4] if len(f) > 4 else 1.0
                ch.translate = f[5] if len(f) > 5 else 0.0
        else:
            return
        self.channels[key] = ch

    def _parse_gauge(self, key, val, category):
        f = split_fields(val)
        if len(f) < 5:
            return
        g = Gauge()
        g.name, g.channel, g.category = key, f[0], category
        g.title, g.units = unquote(f[1]), unquote(f[2])
        nums = (f[3:11] + ['0'] * 8)[:8]
        g.lo, g.hi, g.lo_danger, g.lo_warn, g.hi_warn, g.hi_danger, g.digits, _ = nums
        self.gauges[key] = g

    def load_tune(self, path):
        """Numeric constants from a .msq so expressions like maf_range resolve."""
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError):
            return
        for el in root.iter():
            if not el.tag.endswith('constant') and not el.tag.endswith('pcVariable'):
                continue
            name, text = el.get('name'), (el.text or '').strip()
            if not name or '\n' in text:
                continue
            if text.startswith('"'):
                opts = self._bit_options.get(name)
                if opts and unquote(text) in opts:
                    self.constants[name] = float(opts.index(unquote(text)))
                continue
            try:
                self.constants[name] = float(text)
            except ValueError:
                pass

    # ------------------------------------------------------------ compile
    def _num(self, v, default=0.0):
        if isinstance(v, (int, float)):
            return float(v)
        v = str(v).strip()
        if v.startswith('{'):
            try:
                return compile_expr(v.strip('{} '), self._resolve)(({}, set()))
            except (ExprError, KeyError, ZeroDivisionError, ValueError, OverflowError):
                return default
        try:
            return float(unquote(v))
        except ValueError:
            return default

    def _compile(self):
        for ch in self.channels.values():
            if ch.kind == 'scalar':
                ch.scale = self._num(ch.scale, 1.0)
                ch.translate = self._num(ch.translate, 0.0)
            elif ch.kind == 'expr':
                try:
                    ch.expr = compile_expr(ch.expr_text, self._resolve)
                except ExprError:
                    ch.expr = None
        for g in self.gauges.values():
            for attr, d in (('lo', 0), ('hi', 100), ('lo_danger', -1e9), ('lo_warn', -1e9),
                            ('hi_warn', 1e9), ('hi_danger', 1e9), ('digits', 0)):
                setattr(g, attr, self._num(getattr(g, attr), d))
            g.digits = int(max(0, min(4, g.digits)))
        enabled = []
        for name, label, fmt, cond in self.datalog:
            if cond:
                try:
                    if not compile_expr(cond)(self.constants):
                        continue
                except (ExprError, KeyError):
                    pass
            enabled.append((name, label, fmt))
        self.datalog = enabled

    # ------------------------------------------------------------ decode
    def _resolve(self, ctx, name):
        values, busy = ctx
        if name in values:
            return values[name]
        ch = self.channels.get(name)
        if ch is not None and ch.kind == 'expr' and ch.expr is not None and name not in busy:
            busy.add(name)
            try:
                v = ch.expr(ctx)
            finally:
                busy.discard(name)
            values[name] = v
            return v
        if name in self.constants:
            return self.constants[name]
        raise KeyError(name)

    def decode(self, block, extra=None):
        """Raw och block -> {channel: value}.  Unresolvable channels are NaN."""
        values = dict(extra or {})
        n = len(block)
        for ch in self.channels.values():
            if ch.kind == 'expr' or ch.offset is None or ch.offset + ch.size > n:
                continue
            raw = struct.unpack_from('>' + ch.fmt, block, ch.offset)[0]
            if ch.kind == 'bits':
                lo, hi = ch.bits
                values[ch.name] = float((int(raw) >> lo) & ((1 << (hi - lo + 1)) - 1))
            else:
                values[ch.name] = (raw + ch.translate) * ch.scale
        ctx = (values, set())
        for ch in self.channels.values():
            if ch.kind == 'expr' and ch.name not in values:
                try:
                    self._resolve(ctx, ch.name) if ch.expr else None
                except (KeyError, ZeroDivisionError, ValueError, OverflowError, TypeError):
                    values[ch.name] = math.nan
                values.setdefault(ch.name, math.nan)
        return values

    def encode(self, values):
        """Inverse of decode for raw scalar/bit channels (simulator use)."""
        block = bytearray(self.och_block_size)
        for ch in self.channels.values():
            if ch.kind != 'scalar' or ch.offset is None or ch.offset + ch.size > len(block) or ch.name not in values:
                continue
            raw = values[ch.name] / (ch.scale or 1.0) - ch.translate
            if ch.fmt != 'f':
                bits = ch.size * 8
                lo, hi = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if ch.fmt.islower() else (0, (1 << bits) - 1)
                raw = int(max(lo, min(hi, round(raw))))
            struct.pack_into('>' + ch.fmt, block, ch.offset, raw)
        for ch in self.channels.values():
            if ch.kind == 'bits' and ch.name in values and ch.offset + ch.size <= len(block):
                lo, hi = ch.bits
                cur = struct.unpack_from('>' + ch.fmt, block, ch.offset)[0]
                mask = ((1 << (hi - lo + 1)) - 1) << lo
                cur = (cur & ~mask) | ((int(values[ch.name]) << lo) & mask)
                struct.pack_into('>' + ch.fmt, block, ch.offset, cur)
        return bytes(block)

    def units(self, name):
        ch = self.channels.get(name)
        return ch.units if ch else ''


def project_flags(properties_path):
    """ecuSettings=CAN_COMMANDS_OFF|CELSIUS|... -> ({'CELSIUS'}, {'CAN_COMMANDS'})"""
    flags, off = set(), set()
    try:
        for line in Path(properties_path).read_text(encoding='latin-1').splitlines():
            if line.startswith('ecuSettings='):
                for item in line.split('=', 1)[1].split('|'):
                    item = item.strip()
                    if item.endswith('_OFF'):
                        off.add(item[:-4])
                    elif item and item != 'DEFAULT':
                        flags.add(item)
    except OSError:
        pass
    return flags, off


def load_project(project_dir):
    project = Path(project_dir)
    cfg = project / 'projectCfg'
    flags, off = project_flags(cfg / 'project.properties')
    tunes = [p for p in (project / 'CurrentTune.msq', cfg / 'pcVariableValues.msq') if p.exists()]
    return Definition(cfg / 'mainController.ini', flags, tunes, off)
