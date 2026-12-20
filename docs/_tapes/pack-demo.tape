# vacpack CLI Demo
# Demonstrates: zero-config single-file executable packing, direct execution, and signature verification

Output docs/assets/demos/pack-demo.gif

Set Shell "bash"
Set FontFamily "SauceCodePro Nerd Font Mono"
Set FontSize 15
Set LineHeight 1.18
Set Width 920
Set Height 610
Set Padding 24
Set Margin 18
Set MarginFill "#6366F1"
Set BorderRadius 12
Set WindowBar Colorful
Set TypingSpeed 35ms
Set Theme "Catppuccin Mocha"

Hide
Type `REPO="$PWD"; export PS1='\[\e[38;2;129;140;248;1m\]❯\[\e[0m\] '; mkdir -p /tmp/vacpack-demo && cd /tmp/vacpack-demo && rm -f pyfiglet pyfiglet.sha256`
Enter
Type `uvx() { if [ "$1" = "vacpack" ]; then shift; "$REPO/.venv/bin/vacpack" "$@"; else command uvx "$@"; fi; }`
Enter
Type `clear`
Enter
Sleep 500ms
Show

Type "# Seal a Python package into one signed binary"
Enter
Sleep 350ms

Type "uvx vacpack pack --package pyfiglet --output ./pyfiglet"
Enter
Sleep 7s

Type './pyfiglet -f ansi_shadow -c blue "vacpack"'
Enter
Sleep 2.5s

Type "uvx vacpack verify --check-signature ./pyfiglet"
Enter
Sleep 4s
