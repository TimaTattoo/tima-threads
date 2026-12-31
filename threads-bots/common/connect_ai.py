"""Одноразово: ключ Claude API -> claude_key.txt, перевірка одним коротким запитом."""
import getpass
import sys

import ai


def main():
    print("Ключ створюється на platform.claude.com, розділ API keys. Він починається з sk-ant-")
    print("Встав його правою кнопкою миші й натисни Enter. На екрані він не показується, це нормально.")
    key = getpass.getpass("Ключ: ").strip()
    if not key.startswith("sk-ant-"):
        print("Це не схоже на ключ Claude API.")
        return 1
    try:
        ai.request(key, "claude-haiku-5-5", "Відповідай одним словом.", "Напиши: працює")
    except ai.AIError as e:
        print("Не вийшло:", e)
        return 1
    ai.KEY.write_text(key, encoding="utf-8")
    print("Готово. Обидва боти вже можуть писати складні відповіді через Claude.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
