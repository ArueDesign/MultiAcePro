"""Makes a patched copy of the v2.00 tree and loads the modules out of it."""
import atexit
import importlib
import io
import os
import shutil
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
RFID = os.path.dirname(HERE)
SRC = os.environ.get('MULTIACE_SRC') or os.path.join(
    os.path.dirname(RFID), 'rel', '2.00', 'multiace')
sys.dont_write_bytecode = True
sys.path.insert(0, RFID)
import apply as rfid_apply  # noqa: E402

TMP = tempfile.mkdtemp(prefix='rfid-test-')
atexit.register(shutil.rmtree, TMP, True)
PATCHED = os.path.join(TMP, 'multiace')
shutil.copytree(SRC, PATCHED,
                ignore=shutil.ignore_patterns('__pycache__', 'vendor'))
_log = io.StringIO()
if rfid_apply.run(PATCHED, web=True, out=lambda m: print(m, file=_log)):
    sys.exit(_log.getvalue())

serial = types.ModuleType('serial')
serial.SerialException = type('SerialException', (Exception,), {})
serial.Serial = object
sys.modules.setdefault('serial', serial)


def extras(root, name):
    """The package klipper/extras of `root` under its own name."""
    p = types.ModuleType(name)
    p.__path__ = [os.path.join(root, 'klipper', 'extras')]
    sys.modules[name] = p
    return lambda m: importlib.import_module('%s.%s' % (name, m))


new = extras(PATCHED, 'mace_new')
old = extras(SRC, 'mace_old')


def make_ace(load, unit, caps=('rc522_tunnel', 'v2_command_set')):
    """The real MultiAce class (tag store, spool table, type split) on the
    simulated unit; only construction, transport and printer are replaced."""
    ace_mod = load('ace')
    from sim import Reactor

    class Ace(ace_mod.MultiAce):
        def __init__(self):
            pass

        def send_request_to(self, idx, req, cb):
            r = unit.request(req['method'], req['params'])
            if r is not None:
                cb(self=self, response=r)

        def save_variable(self, k, v, write=False):
            self.save_variables.allVariables[k] = v

        def _stop_feeding(self, slot, idx=None):
            self.moved = unit.stop(slot)

        def _read_decoder(self, idx, slot):
            return int(self.moved)

        def _cap(self, idx, name, default=None):
            return name in caps or default

        def _is_actively_printing(self):
            return False

        def _get_heads_for_ace_slot(self, idx, slot):
            return []

        def _v2_get_slot_status(self, idx, slot):
            return 'ready'

        def log_always(self, m, *a):
            self.said.append(str(m))

        log_warn = log_always

        def _t(self, key, **kw):
            return '%s %s' % (key, kw)

    a = Ace()
    a.said = []
    a.reactor = Reactor(unit)
    a.printer = types.SimpleNamespace(lookup_object=lambda n, d=None: d)
    a.save_variables = types.SimpleNamespace(allVariables={})
    a.spool_db_path = os.path.join(TMP, 'spools.json')
    a.spool_mode, a.spoolman_url = 'local', ''
    a._fa_log = types.SimpleNamespace(info=lambda *x: None)
    a._protocols = {0: object()}
    a._ace_devices = ['x']
    for n in ('_v2_filament_info_per_ace', '_v2_filament_info_empty',
              '_v2_filament_info_pending', '_v2_rfid_rescan_pending',
              '_rescan_bind_pending', '_rescan_bind_targets', '_spools',
              '_spool_binding', '_gen1_tunnel_reads', '_rc_last_uid',
              '_rc_last_fmt', '_spool_ident_fill', '_slot_overrides',
              '_head_source', '_unit_place_of_idx'):
        setattr(a, n, {})
    a._unit_places = []
    a._known_main_types_cache = {
        'ABS', 'ASA', 'PA', 'PA-CF', 'PA-GF', 'PA6-CF', 'PA6-GF', 'PC',
        'PC-ABS', 'PEBA', 'PETG', 'PETG-CF', 'PLA', 'PLA-CF', 'PVA', 'TPU'}
    a._gate_status_per_ace = {0: [ace_mod.GATE_AVAILABLE] * 4}
    a._info_per_ace = {0: {'slots': [
        {'index': s, 'status': 'ready' if s in unit.cards else 'empty',
         'slot_status': 'ready', 'rfid': 0, 'type': ''} for s in range(4)]}}
    return a


def reader(load, ace, **kw):
    return load('ace_rc522').AceTagReader(ace, **kw)
