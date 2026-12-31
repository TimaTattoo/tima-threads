"""Запускає Windows щогодини, коли ноут спить: тримає його бодрим, поки боти прочитають Telegram і закінчать роботу."""
import time

from reading import robot

MIN, MAX = 4 * 60, 50 * 60


def busy(m):
    lock = m.acquire_lock(m.LOGS / ".lock")
    if lock is None:
        return True
    lock.close()
    return False


def main(sleep=time.sleep, clock=time.time):
    m = robot()
    m.LOGS.mkdir(exist_ok=True)
    start, free = clock(), 0
    with m.keep_awake():
        while clock() - start < MAX and (clock() - start < MIN or free < 3):     # три вільні перевірки поспіль = усе зроблено
            sleep(20)
            free = 0 if busy(m) else free + 1


if __name__ == "__main__":
    main()
