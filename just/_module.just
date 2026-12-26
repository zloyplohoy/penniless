_ok message:
    @if [ -t 1 ]; then echo {{ quote(GREEN + 'OK' + NORMAL + ' ' + message) }}; else echo {{ quote('OK ' + message) }}; fi

[no-exit-message]
_fail message:
    @if [ -t 1 ]; then echo {{ quote(RED + 'FAIL' + NORMAL + ' ' + message) }}; else echo {{ quote('FAIL ' + message) }}; fi; exit 1
