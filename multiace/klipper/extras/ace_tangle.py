"""Tangle watch for the ACE 2 (MultiAce Pro), a mixin of MultiAce.

An ACE 2 whose spool is stuck goes on reporting 'assisting' and never raises
an error: its own slip check is switched off during feed assist, whatever
SET_FEED_CHECK says (firmware 1.1.31 and ACE2-Open 1.1.60O; HW 2026-12-25: a
tangle at 03:34 was printed as air for six hours). Two numbers of its status
report tell what happens. Read from the firmware's assist loop:

- cont_assist_time: milliseconds since the filament wheel of the lane last
  moved 13 mm, or since the motor started, while the motor pulls. It starts
  at zero with every refill of the buffer (well under a second) and keeps its
  value while the motor rests. If no filament comes, it only climbs.
- feed_assist_count: goes up with every motor start and with every 13 mm the
  motor turns. If the toolhead takes no filament, it stands still.

The wheel counter itself (get_feed_info) is no use here: every refill sets it
to zero, so whole refills are missed between two reads.

The status report arrives once a second anyway, nothing extra is sent.
"""
import collections
import logging

from .ace_protocol import GATE_EMPTY

# The motor pulls this long without 13 mm of filament ([ace] tangle_time). An
# empty lane ends by itself at 4 s, so the limit must stay above that.
TANGLE_TIME = 6.
TANGLE_TIME_MIN = 5.
# ... and the extruder used at least this much in that time. More than one
# step of the timer (13.6 mm): with less, slow filament looks stuck.
TANGLE_USED = 15.
# The extruder used this much and the unit was not asked for a refill: the
# extruder does not take the filament (clogged nozzle, ground filament). The
# buffer holds a few cm. A lane with longer pauses raises its own limit.
NO_DRAW_MM = 150.
NO_DRAW_GAPS = 4.
# Refills that must have been seen before their absence means anything.
NO_DRAW_PROOF = 5
# Wait before a pause that did not happen is tried again (s).
PAUSE_RETRY = 15.


class TangleWatch:
    """The judgement alone, for one unit. Without Klipper, for the tests."""

    def __init__(self, seconds=TANGLE_TIME):
        self.seconds = seconds
        self.max_pull = 0.      # longest pull that ended well (s)
        self.max_gap = 0.       # most filament used between two refills (mm)
        self.refills = 0
        self.lane = None
        self.carry = {}         # lane -> (s, mm) of earlier visits
        self.restart()

    def switch(self, lane):
        """Another lane (None = not watched). A visit that ended in the
        middle of a hopeless pull counts for the next one: the visits of a
        multi-colour print can be shorter than the limit."""
        if self._rises >= 2 and self.pull >= 1. and self.used >= TANGLE_USED:
            pull, used = self.carry.get(self.lane, (0., 0.))
            self.carry[self.lane] = (pull + self.pull, used + self.used)
        elif self._samples >= 3 and not self._rises:
            # The visit ended with a resting motor: the buffer is full.
            self.carry.pop(self.lane, None)
        self.lane = lane
        self.restart()

    def forget(self):
        """New print or resume."""
        self.carry.clear()
        self.lane = None
        self.restart()

    def restart(self):
        """Forget the position, keep what was learned about the unit."""
        self._past = collections.deque()    # (time, extruder position)
        self._timer = self._count = self._mark = None
        self._rises = self._samples = 0
        self.pull = self.used = 0.

    def no_draw_limit(self):
        return max(NO_DRAW_MM, NO_DRAW_GAPS * self.max_gap)

    def sample(self, now, ext, timer_ms, count, assisting=True):
        """One status report. Returns 'stuck' (the unit pulls, nothing
        comes), 'no_draw' (the extruder turns, nothing is taken) or None."""
        last, self._timer = self._timer, timer_ms
        self._samples += 1
        self._past.append((now, ext))
        while now - self._past[0][0] > 120.:
            self._past.popleft()
        if last is None or count != self._count:
            if last is not None:
                self.refills += 1
                # Half the limit at most: a real fault must not teach it.
                self.max_gap = max(self.max_gap,
                                   min(ext - self._mark, NO_DRAW_MM / 2.))
            self._count, self._mark = count, ext
        if not assisting:
            # The filament runs through a resting unit without any refill.
            self._mark = ext
        if last is None:
            return None
        if assisting and timer_ms > last:
            self._rises += 1
        else:
            if timer_ms < last:
                self.max_pull = max(self.max_pull, last / 1000.)
                if self._rises and self._samples > 3:
                    # Filament came. (The first reports can still show the
                    # lane before.)
                    self.carry.pop(self.lane, None)
            self._rises = 0
        if self._rises >= 2:
            # Extruder position when this pull began. The first sample after
            # that moment is taken, so the length is never too high.
            self.pull = timer_ms / 1000.
            begin = now - self.pull
            self.used = ext - next(
                (e for t, e in self._past if t >= begin), ext)
            if (self.used >= TANGLE_USED and self.pull
                    + self.carry.get(self.lane, (0.,))[0] >= self.seconds):
                return 'stuck'
        elif not self._rises and self.refills >= NO_DRAW_PROOF:
            self.used = ext - self._mark
            if self.used >= self.no_draw_limit():
                return 'no_draw'
        return None


class TangleMixin:

    def _tangle_init(self, config):
        self.tangle_pause = config.getboolean('tangle_detection', True)
        self._tangle_pause_cfg = self.tangle_pause
        self.tangle_time = config.getfloat(
            'tangle_time', TANGLE_TIME, minval=TANGLE_TIME_MIN, maxval=60.)
        self._tangle_watch = {}         # unit -> TangleWatch
        self._tangle_lane_now = {}      # unit -> (head, slot) being watched
        self._tangle_verdict = {}       # unit -> verdict of the last report
        self._tangle_tail = {}          # head -> source whose spool ended
        self._tangle_told = set()       # (unit, slot, verdict) already told
        self._tangle_pausing = False
        self._tangle_retry_at = 0.
        self._tangle_err_at = 0.

    def _tangle_state(self):
        """'ready' with a unit that can be watched, else 'none' (the page
        hides the switch)."""
        try:
            for idx in range(len(self._ace_devices)):
                if (self._connected_per_ace.get(idx, False)
                        and self._cap(idx, 'has_assist_timer')):
                    return 'ready'
        except Exception:
            pass
        return 'none'

    def _tangle_reset(self, fresh):
        """Print start (fresh) and resume, from _on_print_start."""
        for idx, watch in self._tangle_watch.items():
            if fresh:
                self._tangle_watch[idx] = TangleWatch(self.tangle_time)
            else:
                watch.forget()
        self._tangle_lane_now.clear()
        self._tangle_verdict.clear()
        self._tangle_told.clear()
        self._tangle_retry_at = 0.

    def _tangle_note_end(self):
        """What a healthy print looks like, for the limits."""
        for idx, w in self._tangle_watch.items():
            if w.refills:
                logging.info(
                    '[multiACE] [tangle] MMU %d: %d refills, longest pull '
                    '%.1f s (limit %.1f), most filament between two refills '
                    '%.0f mm (limit %.0f)'
                    % (self._raw(idx), w.refills, w.max_pull, w.seconds,
                       w.max_gap, w.no_draw_limit()))

    def _tangle_lane(self, idx):
        """(head, slot, load) if unit idx feeds the head that prints right
        now and nothing else moves its filament, else None."""
        if getattr(self, 'toolhead', None) is None:
            return None
        extruder = self.toolhead.get_extruder()
        head = getattr(extruder, 'extruder_index',
                       getattr(extruder, 'extruder_num', None))
        if head is None:
            return None
        if self._swap_in_progress or self._head_loading(head):
            return None
        if (not self._is_actively_printing()
                or self._fa_context != 'print'
                or not self._auto_feed_enabled
                or self._pickcheck_active
                or getattr(self, '_v2_active_rev_assist', False)
                or self._reconnecting_per_ace.get(idx, False)
                or self._is_flow_calibrating()
                or not self.head_uses_ace(head)):
            return None
        source = self._head_source.get(head)
        if not source or source.get('load_failed'):
            return None
        slot = int(source.get('slot', -1))
        if int(source.get('ace_index', -1)) != idx or not 0 <= slot <= 3:
            return None
        gates = self._gate_status_per_ace.get(idx) or []
        if slot < len(gates) and gates[slot] == GATE_EMPTY:
            # The end of the spool left the unit. The rest in the tube prints
            # well with a resting unit, and the runout sensor at the toolhead
            # ends it, also when a new spool is already in the slot. Every
            # load makes a new source, that ends the exception.
            self._tangle_tail[head] = source
        if self._tangle_tail.get(head) is source:
            return None
        return (head, slot, id(source))

    def _tangle_status(self, idx, result):
        """Every status report of a unit passes here (heartbeat callback)."""
        try:
            if not self._cap(idx, 'has_assist_timer'):
                return
            watch = self._tangle_watch.get(idx)
            if watch is None:
                watch = self._tangle_watch[idx] = TangleWatch(
                    self.tangle_time)
            lane = self._tangle_lane(idx)
            if lane != self._tangle_lane_now.get(idx):
                watch.switch(lane)
                self._tangle_lane_now[idx] = lane
            self._tangle_verdict[idx] = None
            if lane is None:
                return
            head, slot = lane[:2]
            now = self.reactor.monotonic()
            ext = self.toolhead.get_extruder().find_past_position(
                self.printer.lookup_object('mcu').estimated_print_time(now))
            slots = result.get('slots') or []
            state = (slots[slot].get('slot_status')
                     if slot < len(slots) else None)
            verdict = watch.sample(
                now, ext, float(result.get('cont_assist_time') or 0.),
                int(result.get('feed_assist_count') or 0),
                state == 'assisting')
            self._tangle_verdict[idx] = verdict
            if verdict:
                self._tangle_found(idx, lane, verdict, watch, now)
        except Exception:
            # Never let this reach the reactor: Klipper would shut down.
            now = self.reactor.monotonic()
            if now >= self._tangle_err_at:
                self._tangle_err_at = now + 300.
                logging.exception('[multiACE] tangle watch failed')

    def _tangle_found(self, idx, lane, verdict, watch, now):
        head, slot = lane[:2]
        key = (idx, slot, verdict)
        args = dict(ace=self._disp(idx), slot=self._disp(slot),
                    head=self._disp(head), used=int(watch.used),
                    secs=int(watch.pull))
        if key not in self._tangle_told:
            logging.warning(
                '[multiACE] [tangle] %s: MMU %d slot %d head %d, unit pulls '
                'for %.1f s, extruder used %.0f mm, pause=%s'
                % (verdict, self._raw(idx), self._raw(slot), self._raw(head),
                   watch.pull, watch.used, self.tangle_pause))
        if not self.tangle_pause:
            if key not in self._tangle_told:
                self._tangle_told.add(key)
                self.log_warn(self._t('msg.tangle_%s_warn' % verdict, **args))
            return
        if self._tangle_pausing or now < self._tangle_retry_at:
            return
        self._tangle_pausing = True
        detail = self._t('msg.tangle_%s' % verdict, **args)
        self.reactor.register_timer(
            lambda et: self._tangle_do_pause(idx, lane, key, detail),
            self.reactor.NOW)

    def _tangle_do_pause(self, idx, lane, key, detail):
        """One-shot timer: resumable pause with a message on the screen."""
        try:
            # A running command holds the queue; wait for it, then look again.
            self.gcode.run_script('')
            if (not self.tangle_pause or not self._tangle_verdict.get(idx)
                    or self._tangle_lane(idx) != lane):
                logging.info('[multiACE] [tangle] over before the pause')
                return self.reactor.NEVER
            if key not in self._tangle_told:
                self._tangle_told.add(key)
                try:
                    self.gcode.run_script('RESPOND TYPE=error MSG="%s"'
                                          % detail.replace('"', "'"))
                    em = self.printer.lookup_object('exception_manager', None)
                    if em is not None:
                        em.raise_exception_async(
                            id=em.list.MODULE_ID_FEEDING, index=lane[0],
                            code=210, message=detail, oneshot=1, level=2)
                except Exception:
                    logging.exception('[multiACE] tangle message failed')
            try:
                self.gcode.run_script('PAUSE')
            except Exception:
                # The macro can fail after the print has stopped.
                logging.exception('[multiACE] tangle PAUSE failed')
            if self._is_actively_printing():
                # Stock skips a PAUSE inside an excluded object.
                logging.info('[multiACE] [tangle] PAUSE had no effect, next '
                             'try in %d s' % PAUSE_RETRY)
            else:
                # An armed ACE 2 pulls again at every touch of the filament.
                self._stop_fa_for_head(lane[0], why='tangle pause')
        except Exception:
            logging.exception('[multiACE] tangle pause failed')
        finally:
            self._tangle_retry_at = self.reactor.monotonic() + PAUSE_RETRY
            self._tangle_pausing = False
        return self.reactor.NEVER

    cmd_ACE_SET_TANGLE_DETECTION_help = (
        '[multiACE] Tangle detection (ENABLE=0|1): pause the print when the '
        'spool is stuck or the toolhead takes no filament. ACE 2 only. Live '
        '+ write-through (writes the tangle_detection config line; '
        'PERSIST=0 = until restart). Off = warnings only.')

    def cmd_ACE_SET_TANGLE_DETECTION(self, gcmd):
        enable = bool(gcmd.get_int('ENABLE', 1, minval=0, maxval=1))
        self.tangle_pause = enable
        self._tangle_told.clear()
        sfx = self._wt_persist(gcmd, 'tangle_detection',
                               'true' if enable else 'false', None,
                               shadow_attr='_tangle_pause_cfg',
                               shadow_val=enable)
        self.log_always('[multiACE] Tangle detection %s%s'
                        % ('ON' if enable else 'OFF (warnings only)', sfx))
