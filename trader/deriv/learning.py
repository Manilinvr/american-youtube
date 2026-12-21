"""Разбор демо-контрактов. Модель не управляет покупками и не требует токена."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MSK = timezone(timedelta(hours=3))


def load_days(folder):
    days = defaultdict(list)
    seen = {}
    for path in sorted(folder.glob("????-??-??.json")):
        for x in json.loads(path.read_text(encoding="utf-8"))["closed"]:
            if x.get("virtual") or x.get("status") not in ("won", "lost"):
                continue
            cid = x.get("contract_id")
            if not cid:
                raise ValueError("Нет номера демо-контракта")
            if cid in seen:
                if seen[cid] != x:
                    raise ValueError("Расхождение в повторной записи")
                continue
            seen[cid] = x
            t = datetime.fromisoformat(x["time"].replace("Z", "+00:00")).astimezone(MSK)
            if (x["profit"] > 0) != (x["status"] == "won") or x["stake"] <= 0:
                raise ValueError("Некорректный результат")
            days[t.date().isoformat()].append(dict(x, day=t.date().isoformat(), hour=t.hour, minute=t.strftime("%H:%M")))
    return days


def total(rows):
    return sum(round(r["profit"] * 100) for r in rows) / 100


def summary(rows):
    if not rows:
        return "нет сделок"
    wins = sum(x["profit"] > 0 for x in rows)
    return f"{wins}/{len(rows)} побед ({wins / len(rows):.2%}), {total(rows):+.2f} USD"


def estimate(history):
    # Сглаживание к 50% с весом 20 наблюдений. Порог данных — рабочая гипотеза.
    if len(history) < 30 or len({x["day"] for x in history}) < 5:
        return None
    return (10 + sum(x["profit"] > 0 for x in history)) / (20 + len(history))


def replay(days):
    history = defaultdict(list)
    for day in sorted(days):
        decisions = []
        for x in days[day]:
            p = estimate(history[x["scheme"]])
            # Только котировка до покупки, без использования конечной выплаты.
            flag = p is not None and p * (1 + x["payout_pct"]) < 1
            decisions.append((x, p, flag))
        yield day, decisions
        for x in days[day]:
            history[x["scheme"]].append(x)


def report(days):
    if not days:
        raise ValueError("Нет закрытых демо-контрактов")
    rows, kept, flagged = [], [], []
    lines = ["# Deriv — проверка на прошлых днях", "",
             "Только демо. Оценки не влияют на торговлю. Суммы в виртуальных USD.",
             "Для каждой схемы берём только предыдущие дни. При менее чем 30 сделках",
             "или 5 днях оставляем все входы. Иначе оценка = (победы + 10) / (сделки + 20).",
             "Отмечаем входы ниже окупаемости по исходной котировке. Это гипотеза,",
             "пропущенные входы и изменение доступного лимита риска не моделируются.", "",
             "| День МСК | Факт | Без отмеченных | Отмечено |",
             "|---|---|---|---|"]
    for day, decisions in replay(days):
        actual = [x for x, _, _ in decisions]
        accepted = [x for x, _, flag in decisions if not flag]
        daily = [x for x, _, flag in decisions if flag]
        rows.extend(actual)
        kept.extend(accepted)
        flagged.extend(x for x, _, flag in decisions if flag)
        lines.append(f"| {day} | {summary(actual)} | {summary(accepted)} | {len(actual)-len(accepted)} |")
    lines += ["", "Факт — " + summary(rows), "", "Без отмеченных — " + summary(kept),
              "", "Отмечено — " + summary(flagged),
              "", f"Разница по сумме {total(kept)-total(rows):+.2f} USD. "
              "Историческая проверка не гарантирует результат на новых данных.",
              "", f"## Разбор за {day} МСК", "",
              "Отмеченные за день — " + summary(daily),
              f"Из них прибыльных входов {sum(x['profit'] > 0 for x in daily)}, "
              f"убыточных {sum(x['profit'] < 0 for x in daily)}.", "",
              "Срезы пересекаются. Убыток сам по себе не доказывает ошибку стратегии."]
    for key, title in [("scheme", "Схема"), ("pair", "Пара"), ("hour", "Час"),
                       ("side", "Направление"), ("expiry_min", "Срок, мин")]:
        groups = defaultdict(list)
        for x in actual:
            groups[x[key]].append(x)
        lines += ["", f"| {title} | Итог дня |", "|---|---|"]
        for label, group in sorted(groups.items(), key=lambda item: total(item[1])):
            lines.append(f"| {label} | {summary(group)} |")
    def cluster(x):
        return x["minute"], x["pair"], x["side"], x["expiry_min"]
    counts = Counter(map(cluster, actual))
    lines += ["", "## Убыточные входы", "",
              "Совпадения — число контрактов в ту же минуту с той же парой, стороной и сроком.",
              "Они могут зависеть от одного движения цены. Оценка до начала дня округлена.",
              "", "| МСК | Пара | Сторона | Мин | Схема | Оценка | Порог окупаемости | Ниже порога | Совпадения с учётом входа | USD |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for x, p, flag in sorted(decisions, key=lambda d: d[0]["minute"]):
        if x["profit"] >= 0:
            continue
        score = "мало данных" if p is None else f"{p:.2%}"
        verdict = "—" if p is None else ("да" if flag else "нет")
        lines.append(f"| {x['minute']} | {x['pair']} | {x['side']} | {x['expiry_min']} | "
                     f"{x['scheme']} | {score} | {1/(1+x['payout_pct']):.2%} | {verdict} | "
                     f"{counts[cluster(x)]} | {x['profit']:.2f} |")
    by_scheme = defaultdict(list)
    for x in rows:
        by_scheme[x["scheme"]].append(x)
    lines += ["", "## Обновлённые оценки на следующий день", "",
              "| Схема | Все дни | Оценка победы |", "|---|---|---|"]
    for name, group in sorted(by_scheme.items()):
        p = estimate(group)
        score = "мало данных" if p is None else f"{p:.2%}"
        lines.append(f"| {name} | {summary(group)} | {score} |")
    return "\n".join(lines) + "\n"


def refresh(root=ROOT):
    days = load_days(root / "state")
    content = report(days)
    path = root / "learning" / (max(days) + ".md")
    path.parent.mkdir(exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(content, encoding="utf-8")
    temp.replace(path)
    return path


if __name__ == "__main__":
    print(refresh())
