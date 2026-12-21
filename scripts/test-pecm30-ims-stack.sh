#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"
early=$root/out/pecm30-ims-early-20261213
kernel=$early/kbuild/arch/arm64/boot/Image
test "$(sha256sum "$kernel" | cut -d' ' -f1)" = db09547727426f3ce8b5c4555e92a55ba410cf9e5bf72314f5b71893c781cd73
profiles=(volte-sms volte-vonr-sms detach)
arguments=()
extra=
admission=no
incall=no
regrant=no
radio=no
settle=no
if [[ $# == 1 && $1 == --settle ]]; then
    settle=yes
    radio=yes
    regrant=yes
    revision_name=settle
    python3 -IB scripts/build-pecm30-ims-settle.py --verify-only
    set -- --vops-order
fi
if [[ $# == 1 && $1 == --nr-ready ]]; then
    radio=yes
    set -- --fastcall
fi
if [[ $# == 1 && ( $1 == --regrant || $1 == --vops-gate || $1 == --recheck || $1 == --vops-probe || $1 == --fastcall ) ]]; then
    regrant=yes
    revision_name=${1#--}
    if [[ $revision_name == recheck ]]; then python3 -IB scripts/build-pecm30-ims-recheck.py --verify-only; fi
    if [[ $revision_name == vops-probe || $revision_name == fastcall ]]; then
        python3 -IB "scripts/build-pecm30-ims-$revision_name.py" --verify-only
    elif [[ $revision_name == vops-gate || $revision_name == recheck ]]; then
        python3 -IB scripts/build-pecm30-ims-regrant.py --vops-gate --verify-only
    else
        python3 -IB scripts/build-pecm30-ims-regrant.py --verify-only
    fi
    set -- --vops-order
fi
if [[ $# == 1 && $1 == --incall ]]; then
    incall=yes
    set -- --vops-order
fi
if [[ $# == 1 && ( $1 == --admission || $1 == --smsqueue || $1 == --alive || $1 == --match || $1 == --vops-order ) ]]; then
    admission=yes
    revision=${1#--}
    set -- --readback
fi
if [[ $# == 1 && ( $1 == --speech-idle || $1 == --speech-handoff || $1 == --readback ) ]]; then
    variant=${1#--}
    if [[ $admission == yes ]]; then variant=$revision; fi
    if [[ $variant == speech-idle ]]; then variant=speech-stack; fi
    python3 -IB "scripts/build-pecm30-ims-$variant.py" --verify-only
    stamp=20261213
    if [[ $variant == vops-order ]]; then stamp=20261214; fi
    destination=$variant
    if [[ $incall == yes ]]; then destination=incall; fi
    if [[ $regrant == yes ]]; then destination=$revision_name; fi
    work=$(mktemp -d "$root/out/pecm30-ims-$destination-$stamp/replay.XXXXXXXX")
    profiles=(volte-sms volte-vonr-sms owner-lost)
    if [[ $variant == readback ]]; then profiles+=(readback); fi
    arguments=("$work")
    if [[ $admission == yes ]]; then
        profiles=(volte-sms volte-vonr-sms)
        arguments+=("--$destination")
        if [[ $radio == yes && $settle == no ]]; then arguments=("$work" --nr-ready); fi
    fi
    extra=' ims_speech_replay=1'
    if [[ $variant == alive || $variant == match || $variant == vops-order ]]; then
        extra+=' ims_boot_notice=1'
        profiles+=(vops-lost)
        if [[ $destination == recheck ]]; then profiles+=(vops-recovered); fi
        if [[ $destination == vops-probe || $destination == fastcall ]]; then profiles=(vops-probe); fi
        if [[ $settle == yes ]]; then profiles=(readback); fi
    fi
else
    test $# = 0
    python3 -IB scripts/build-pecm30-ims-incoming.py --withdraw --verify-only
    work=$(mktemp -d "$root/out/pecm30-ims-withdraw-20261213/replay.XXXXXXXX")
fi
printf 'Guest directory: %s\n' "$work"
export TMPDIR=$work
python3 -IB scripts/tests/pecm30-ims-stack-guest.py "${arguments[@]}" >"$work/files.list"
cd "$work"
"$early/kbuild/usr/gen_init_cpio" files.list >init.cpio
truncate -s 192M mock.raw
sfdisk --quiet mock.raw <<'GPT'
label: gpt
size=64MiB, name=nvram
size=64MiB, name=nvdata
size=32MiB, name=nvcfg
size=8MiB, name=protect1
size=8MiB, name=protect2
GPT
sha256sum mock.raw >disk.sha256
options=(-cpu cortex-a76 -m 1024 -nodefaults -nic none -display none -nographic -serial stdio -monitor none -no-reboot
         -drive file=mock.raw,format=raw,if=none,id=mock,snapshot=on -device virtio-blk-device,drive=mock,serial=ims-nv-mock)
qemu-system-aarch64 -machine virt,gic-version=3,dumpdtb=target.dtb "${options[@]}" -kernel "$kernel"
test "$(fdtget target.dtb / compatible)" = linux,dummy-virt
fdtput -t s target.dtb / compatible oppo,pecm30 linux,dummy-virt
for index in "${!profiles[@]}"; do
    profile=${profiles[index]}
    log=$profile.log
    limit=135
    if [[ $profile == readback ]]; then limit=200; fi
    timeout "$limit" qemu-system-aarch64 -machine virt,gic-version=3 "${options[@]}" -kernel "$kernel" -dtb target.dtb -initrd init.cpio \
        -append "console=ttyAMA0 rdinit=/init panic=-1 loglevel=5 androidboot.serialno=PECM30TEST000001 guest_nr=$index$extra" >"$log" 2>&1
    sha256sum --quiet -c disk.sha256
    grep -q "IMS-GUEST $profile pass" "$log" || { tail -12 "$log"; exit 1; }
    grep -q 'all four passive inspections passed' "$log"
    if [[ $radio == yes ]]; then
        grep -q 'fresh radio query confirmed after preview' "$log"
        awk '/^virtual gsmtty5 AT\+CIREP\?/ { queries++ }
             /^all four passive inspections passed/ { before = queries }
             /^virtual gsmtty5 AT\+EIMSCFG=[13],/ { configured = queries }
             END { exit !(before == 2 && configured == 3 && queries == 3) }' "$log"
    fi
    if [[ $incall == yes ]]; then grep -q 'MM in-call candidate checked' "$log"; fi
    if [[ $regrant == yes ]]; then
        grep -q 'MM cutoff guest checked' "$log"
        grep -q 'regrant: Messaging, Voice and IMS present together' "$log"
        grep -Fq 'virtual gsmtty5 AT+CNMI=1,2,2,1,1' "$log"
        if [[ $destination == vops-gate || $destination == recheck || $destination == vops-probe || $destination == fastcall || $settle == yes ]]; then
            if [[ $profile == vops-lost ]]; then
                grep -q 'VoPS loss: only SMS available' "$log"
            else
                grep -q 'VoPS: voice restored only after fresh capabilities' "$log"
            fi
        fi
        if grep -Eq 'messaging support check failed|couldn.t initialize current storages' "$log"; then exit 1; fi
        if [[ $profile != vops-lost ]]; then
            grep -q 'regrant: both replies required and service restoration verified' "$log"
            test "$(grep -c '^virtual gsmtty58 AT+EIMSPDN="confirm",12,0' "$log")" = 1
            test "$(grep -c '^virtual gsmtty58 AT+EIMSPDIS=18,2,0' "$log")" = 1
        fi
    fi
    if grep -Eq 'Traceback|CRITICAL|assertion .*failed|Kernel panic|^virtual [^ ]+ (ATD|ATA|AT\+CMGS|AT\+CMSS|AT\+CGACT=)' "$log"; then exit 1; fi
    if [[ -n $extra ]]; then
        grep -q 'cold ownership verified' "$log"
        if [[ $variant != speech-stack ]]; then grep -q 'verified sealed speech receipt' "$log"; fi
    fi
    if [[ $profile == readback ]]; then
        grep -q 'readback: late prefix without URC verified' "$log"
        grep -q 'readback: final query after ipadd' "$log"
    fi
    if [[ ${variant:-} == readback || $admission == yes ]]; then
        grep -Fq 'virtual gsmtty3 AT+CEREG?' "$log"
        grep -Fq 'virtual gsmtty1 AT+CGATT?' "$log"
        if grep -Eq 'Invalid PECM30 CEREG|open radio control port|^virtual gsmtty1 AT\+CEREG\?' "$log"; then exit 1; fi
    fi
    if [[ $admission == yes ]]; then
        if [[ $variant == vops-order && $profile != volte-sms ]]; then
            grep -q 'VoPS query superseded earlier withdrawal' "$log"
        fi
        if [[ $profile == vops-lost ]]; then
            grep -q 'admission refused: voice support withdrawn before registration' "$log"
            if grep -q 'admission: same owner' "$log"; then exit 1; fi
        else
            expected_profile=$profile
            if [[ $settle == yes ]]; then
                expected_profile=volte-vonr-sms
                grep -q 'readback: settled after prefix' "$log"
                grep -q 'timeline: prefix-confirmed-no-registration 1' "$log"
                grep -q 'timeline: registration-reported 2' "$log"
            fi
            if [[ $profile == vops-probe ]]; then
                expected_profile=volte-vonr-sms
                grep -q 'readback: stale query replaced after VoPS recovery' "$log"
                test "$(grep -c '^virtual: configured readback' "$log")" = 2
            fi
            if [[ $profile == vops-recovered ]]; then
                expected_profile=volte-vonr-sms
                grep -q 'voice recovery: same bearer, two complete samples' "$log"
            fi
            grep -q "admission: same owner, four inspections, single Start and readback $expected_profile" "$log"
            grep -q 'MM and NetAgent: journal confirms same transport, generation, interface and global prefix twice' "$log"
        fi
        test "$(grep -c '^virtual gsmtty5 AT+EIMSCFG=[13],' "$log")" = 1
    fi
    if [[ $profile == owner-lost ]]; then
        grep -q 'owner lost: retirement refused' "$log"
    elif [[ $profile == detach ]]; then
        grep -q 'synthetic NW DETACH + 5636: held' "$log"
        grep -q 'Modem rejected IMS interface down; retain intent' "$log"
    else
        if [[ -n $extra ]]; then
            grep -q 'MM peer and both leases verified' "$log"
            grep -q 'PrepareShutdown: kernel retirement confirmed' "$log"
        fi
        grep -q 'simulated registration: explicit global prefix and capabilities 5' "$log"
        grep -q 'confirmed release, no remaining IMS or APN lease' "$log"
        grep -q 'private six-port MM normal exit' "$log"
    fi
    echo "$profile: passed; mock disk unchanged"
done
