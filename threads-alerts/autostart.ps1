# Бот переїхав у threads-bots\tima. Ця кнопка вмикає нову версію.
$new = Join-Path (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)) "threads-bots\common\start.ps1"
& $new -Key tima
