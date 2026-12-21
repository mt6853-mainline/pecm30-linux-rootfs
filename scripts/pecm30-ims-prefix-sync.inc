class PrefixAdvanced(ValueError):
    """The helper finished the pending prefix after MM took its snapshot."""


def synchronized_prefix(admission, listener, status, sample, deadline):
    control = field(status, 'configuration-control', 'a{sv}')
    switches(control, True, 'private-prefix-waiting')
    require(sample.voice and not sample.mapping[2], 'unexpected prefix advance')
    limit = time.monotonic() + 5
    if deadline is not None:
        limit = min(limit, deadline)
    confirmed = (*sample.mapping[:2], True)
    admission.guard(listener, active=confirmed)
    for position in range(2):
        require(time.monotonic() < limit, 'prefix confirmation timed out')
        current = admission.bus.call('GetStatus', deadline=limit)
        fresh = registration_evidence(current, admission.expected)
        fresh.follows(sample)
        require(fresh == sample._replace(mapping=confirmed), 'registration changed during prefix confirmation')
        switches(field(current, 'configuration-control', 'a{sv}'), False, 'private-prefix-waiting')
        admission.idle_audio(field(current, 'speech-audio', 'a{sv}'), field)
        admission.guard(listener, active=confirmed)
    require(time.monotonic() < limit, 'prefix confirmation timed out')
    return confirmed
