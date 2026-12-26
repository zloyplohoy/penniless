# Helpers for the recipes of any justfile. A module must import this file itself

_colors := 'red=' + quote(RED) + ' green=' + quote(GREEN) + ' normal=' + quote(NORMAL)

# Shell functions for a script that prints one result. fail also stops the script. Only a terminal gets colors
result_functions := 'if [ -t 1 ]; then ' + _colors + '; fi' + '''

    ok() { echo "${green}OK${normal} $1"; }
    fail() { echo "${red}FAIL${normal} $1"; exit 1; }
'''
