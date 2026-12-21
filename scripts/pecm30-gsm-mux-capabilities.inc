def limit_mux_capabilities():
    import ctypes
    import errno

    class CapabilityHeader(ctypes.Structure):
        _fields_ = [('version', ctypes.c_uint32), ('pid', ctypes.c_int)]

    class CapabilityData(ctypes.Structure):
        _fields_ = [('effective', ctypes.c_uint32), ('permitted', ctypes.c_uint32),
                    ('inheritable', ctypes.c_uint32)]

    cap_net_admin = 12
    cap_sys_admin = 21
    pr_capbset_read = 23
    pr_capbset_drop = 24
    pr_set_no_new_privs = 38
    pr_get_no_new_privs = 39
    pr_cap_ambient = 47
    pr_cap_ambient_is_set = 1
    pr_cap_ambient_clear_all = 4
    required = (1 << cap_net_admin) | (1 << cap_sys_admin)
    libc = ctypes.CDLL(None, use_errno=True)
    libc.capget.argtypes = [ctypes.POINTER(CapabilityHeader), ctypes.POINTER(CapabilityData)]
    libc.capget.restype = ctypes.c_int
    libc.capset.argtypes = libc.capget.argtypes
    libc.capset.restype = ctypes.c_int
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    libc.prctl.restype = ctypes.c_int
    header = CapabilityHeader(0x20080522, 0)
    data = (CapabilityData * 2)()

    def checked(result):
        if result < 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
        return result

    def read_capabilities():
        checked(libc.capget(ctypes.byref(header), data))
        return {name: getattr(data[0], name) | getattr(data[1], name) << 32
                for name in ('effective', 'permitted', 'inheritable')}

    initial = read_capabilities()
    if initial['permitted'] & required != required:
        raise PermissionError('cold MUX requires NET_ADMIN and SYS_ADMIN before any TTY access')
    bounding = []
    for capability in range(64):
        result = libc.prctl(pr_capbset_read, capability, 0, 0, 0)
        if result < 0 and ctypes.get_errno() == errno.EINVAL:
            break
        bounding.append(checked(result))
    if sum(value << index for index, value in enumerate(bounding)) & required != required:
        raise PermissionError('cold MUX bounding set lacks the required administration capabilities')
    checked(libc.prctl(pr_cap_ambient, pr_cap_ambient_clear_all, 0, 0, 0))
    for capability, present in enumerate(bounding):
        if present and not required & (1 << capability):
            checked(libc.prctl(pr_capbset_drop, capability, 0, 0, 0))
    checked(libc.prctl(pr_set_no_new_privs, 1, 0, 0, 0))
    for index in range(2):
        data[index].effective = data[index].permitted = (required >> (index * 32)) & 0xffffffff
        data[index].inheritable = 0
    checked(libc.capset(ctypes.byref(header), data))
    final = read_capabilities()
    final_bounding = sum(checked(libc.prctl(pr_capbset_read, index, 0, 0, 0)) << index
                         for index in range(len(bounding)))
    if (final != {'effective': required, 'permitted': required, 'inheritable': 0} or
            final_bounding != required or checked(libc.prctl(pr_get_no_new_privs, 0, 0, 0, 0)) != 1 or
            any(checked(libc.prctl(pr_cap_ambient, pr_cap_ambient_is_set, index, 0, 0))
                for index in range(len(bounding)))):
        raise PermissionError('cold MUX privilege narrowing did not reach the exact no-ptrace profile')
