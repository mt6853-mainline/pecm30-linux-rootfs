        speech = typed(status.get('speech-audio'), 'a{sv}')
        attached = typed(speech.get('backend-attached'), 'b')
        platform = typed(speech.get('cold-platform'), 'a{sv}')
        platform_state = typed(platform.get('state'), 's')
        if (not typed(speech.get('shutdown-requested'), 'b') or not typed(speech.get('start-inhibited'), 'b') or
                typed(speech.get('operation-pending'), 'b') or typed(speech.get('audio-ready'), 'b') or
                typed(speech.get('phase'), 's') != ('idle' if attached else 'unconfigured') or
                typed(speech.get('channel-retired'), 'b') != attached or
                typed(speech.get('normal-channel-release-supported'), 'b') != attached or
                (attached and platform_state not in ('bound', 'claimed-idle')) or
                (not attached and platform_state != 'passive') or
                (typed(speech.get('attempted'), 'b') and (not attached or not typed(speech.get('call-quiet-known'), 'b')))):
            raise ValueError('speech shutdown lacks idle, terminal release or passive ownership proof')
