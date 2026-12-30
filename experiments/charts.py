"""results/raw의 결과로 그래프를 그린다."""
import json
from .common import RAW, ROOT, med
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
from matplotlib import font_manager as fm

for f in fm.findSystemFonts():
    if "NanumGothic" in f: fm.fontManager.addfont(f)
BLUE, ORANGE, INK, MUTED, GRID, BG = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6", "#ffffff"
plt.rcParams.update({"font.family": "NanumGothic", "axes.unicode_minus": False, "figure.facecolor": BG, "axes.facecolor": BG, "savefig.facecolor": BG,
    "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": INK, "font.size": 11, "axes.titlesize": 12.5, "axes.titleweight": "bold", "axes.titlelocation": "left"})
load = lambda n: json.loads((RAW / f"{n}.json").read_text())
OUT = ROOT / "results/charts"


def bars(ax, labels, vals, fmt, title, xlabel, log=False):
    y = range(len(labels))
    if log:   # 로그 눈금에는 0이 없어 막대 길이를 비교할 수 없으므로 점으로 표시한다
        ax.plot(vals, y, "o", ms=9, color=BLUE)
    else:
        ax.barh(y, vals, height=.5, color=BLUE)
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,g}"))
    ax.set_yticks(list(y), labels); ax.invert_yaxis(); ax.set_title(title, pad=12); ax.set_xlabel(xlabel)
    for i, v in enumerate(vals):
        ax.annotate(fmt(v), (v, i), xytext=(10 if log else 6, 0), textcoords="offset points", va="center", fontsize=10.5)
    style(ax)
    if log:
        ax.set_xscale("log"); ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}")); ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter()); ax.set_xlim(.01, 300); ax.set_ylim(len(labels) - .5, -.5); ax.tick_params(which="both", length=0)
    else:
        ax.set_xlim(0, (max(vals) or 1) * 1.25)


def style(ax):
    for s in ("top", "right", "bottom"): ax.spines[s].set_visible(False)
    ax.spines["left"].set_color("#bdbdbd"); ax.tick_params(length=0); ax.grid(axis="x", color=GRID, lw=.8); ax.set_axisbelow(True)


def done(fig, name):
    OUT.mkdir(parents=True, exist_ok=True); fig.tight_layout(w_pad=3); fig.savefig(OUT / name, dpi=170); plt.close(fig); print("  그래프:", name)


def main():
    s = load("01_index")["states"]; L = ["인덱스 없음", "단일", "복합", "커버링"]; K = ["none", "single", "composite", "covering"]
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.4))
    for a, k, t in ((ax[0], "hot", "거래 집중 계좌 (10,000건)"), (ax[1], "normal", "일반 계좌 (36건)")):
        bars(a, L, [s[x][k]["median_ms"] for x in K], lambda v: f"{v:.2f}ms", t, "조회 시간 중앙값 (ms, 로그 눈금)", True)
    done(fig, "1_query_time.png")
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.4))
    bars(ax[0], L, [s[x]["index_mb"] for x in K], lambda v: f"{v:.1f}MB", "추가 저장 공간", "인덱스 크기 (MB)")
    bars(ax[1], L, [s[x]["insert_median_ms"] for x in K], lambda v: f"{v:.0f}ms", "20,000건 INSERT 시간", "중앙값 (ms)")
    done(fig, "2_index_cost.png")

    d = load("03a_withdraw")["load"]; K = ["no_tx", "tx_plain", "for_update", "conditional"]
    fig, ax = plt.subplots(figsize=(9, 3.4))
    bars(ax, ["트랜잭션 없음", "트랜잭션 + 일반 SELECT", "SELECT ... FOR UPDATE", "조건부 UPDATE"], [med([r["money_created"] for r in d[k]]) for k in K],
         lambda v: f"{v:,.0f}원", "동시 출금 800건 뒤 잘못 늘어난 돈", "전체 잔액 차이 (원, 5회 중앙값)")
    done(fig, "3_lost_update.png")

    d = load("03b_deadlock")["load"]; K = list(d)
    N = {"unordered": "순서 없음", "unordered_retry": "순서 없음 + 재시도", "insert_first": "기록 먼저 저장", "ordered": "계좌 번호순",
         "ordered_work_inside": "번호순, 외부 작업 안", "ordered_work_outside": "번호순, 외부 작업 밖"}
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.2))
    bars(ax[0], [N[k] for k in K], [med([r["deadlocks"] for r in d[k]]) for k in K], lambda v: f"{v:,.0f}회", "데드락 발생 횟수", "이체 800건당 횟수 (5회 중앙값)")
    bars(ax[1], [N[k] for k in K], [med([r["tps"] for r in d[k]]) for k in K], lambda v: f"{v:,.0f}건", "초당 완료된 이체", "건/초 (5회 중앙값)")
    done(fig, "4_deadlock.png")

    d = load("04_batch")["strategies"]; K = list(d)
    fig, ax = plt.subplots(figsize=(9.5, 4))
    for j, (f, c, n) in enumerate((("missing", BLUE, "누락"), ("duplicated", ORANGE, "중복"))):
        ys = [i + (j - .5) * .32 for i in range(len(K))]; v = [d[k][f] for k in K]; ax.barh(ys, v, height=.28, color=c, label=n)
        for y, x in zip(ys, v): ax.annotate(f"{n} {x}건", (x, y), xytext=(6, 0), textcoords="offset points", va="center", fontsize=10)
    ax.set_yticks(range(len(K)), ["체크포인트 먼저 저장", "이체 먼저 저장, UNIQUE 없음", "이체 먼저 저장, UNIQUE 있음", "한 트랜잭션 + UNIQUE"])
    ax.invert_yaxis(); ax.set_xlim(0, 125); style(ax); ax.set_xlabel("이체 2,000건 중 건수"); ax.set_title("중단 후 재실행했을 때 누락·중복된 이체", pad=12)
    ax.legend(frameon=False, loc="lower right")
    done(fig, "5_batch.png")


if __name__ == "__main__":
    main()
