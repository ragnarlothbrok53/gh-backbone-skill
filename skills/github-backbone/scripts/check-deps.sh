#!/bin/sh
# github-backbone: check the tools the skill needs and print install commands.
# Never installs anything. POSIX sh. Exit 0 if all required tools are present, 1 otherwise.

missing=0

os_kind() {
  case "$(uname -s 2>/dev/null)" in
    Darwin) echo mac ;;
    Linux)
      if command -v apt-get >/dev/null 2>&1; then echo apt
      elif command -v dnf >/dev/null 2>&1; then echo dnf
      else echo linux; fi ;;
    MINGW*|MSYS*|CYGWIN*) echo windows ;;
    *) echo unknown ;;
  esac
}

hint() {  # $1 = tool
  case "$(os_kind)-$1" in
    mac-git)     echo "brew install git   (or: xcode-select --install)" ;;
    mac-gh)      echo "brew install gh" ;;
    mac-python3) echo "brew install python" ;;
    apt-git)     echo "sudo apt-get install -y git" ;;
    apt-gh)      echo "sudo apt-get install -y gh   (older distros: see https://github.com/cli/cli/blob/trunk/docs/install_linux.md)" ;;
    apt-python3) echo "sudo apt-get install -y python3" ;;
    dnf-git)     echo "sudo dnf install -y git" ;;
    dnf-gh)      echo "sudo dnf install -y gh   (or: sudo dnf install 'dnf-command(config-manager)' and add the gh repo)" ;;
    dnf-python3) echo "sudo dnf install -y python3" ;;
    windows-git)     echo "winget install --id Git.Git -e   (or: scoop install git)" ;;
    windows-gh)      echo "winget install --id GitHub.cli -e   (or: scoop install gh)" ;;
    windows-python3) echo "winget install --id Python.Python.3.13 -e   (or: scoop install python)" ;;
    *) echo "see the $1 website for install instructions" ;;
  esac
}

check() {  # $1 = command, $2 = version flag
  if command -v "$1" >/dev/null 2>&1; then
    printf '  ok       %-8s %s\n' "$1" "$("$1" "$2" 2>&1 | head -n 1)"
  else
    printf '  MISSING  %-8s install: %s\n' "$1" "$(hint "$1")"
    missing=1
  fi
}

echo "github-backbone dependency check ($(os_kind))"
check git --version
check gh --version
check python3 --version

if command -v gh >/dev/null 2>&1; then
  if gh auth status -h github.com >/dev/null 2>&1; then
    echo "  ok       gh auth  logged in to github.com"
  else
    echo "  ACTION   gh auth  not logged in: run 'gh auth login -h github.com' yourself (interactive)"
  fi
fi
echo "  info     jq is not needed (gh has --jq built in)"
exit "$missing"
