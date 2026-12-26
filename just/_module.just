# Recipes that a module can import. It then calls them by its own name, such as just remote _ok

# Print a result that starts with OK. Only a terminal gets colors
_ok message:
    @if [ -t 1 ]; then echo {{quote(GREEN + 'OK' + NORMAL + ' ' + message)}}; else echo {{quote('OK ' + message)}}; fi

# Print a result that starts with FAIL, and stop the recipe that calls it
[no-exit-message]
_fail message:
    @if [ -t 1 ]; then echo {{quote(RED + 'FAIL' + NORMAL + ' ' + message)}}; else echo {{quote('FAIL ' + message)}}; fi; exit 1
