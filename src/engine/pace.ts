/** 재생이 밀리면 그리는 크기를 줄이고, 그래도 안 되면 한두 장씩 걸러 그린다. 여유가 생기면 되돌린다(N05). 시간은 모두 밀리초. */
export const STEPS: readonly { /** 그리는 크기 */ k: number; /** 몇 장마다 한 장 */ skip: number }[] = [{ k: 1, skip: 1 }, { k: 0.8, skip: 1 }, { k: 0.64, skip: 1 }, { k: 0.5, skip: 1 }, { k: 0.4, skip: 1 }, { k: 0.4, skip: 2 }, { k: 0.4, skip: 3 }];
const SMALL = STEPS.findIndex(s => s.skip > 1) - 1;
export class Pace {
  /** 지금 단계(0이 제 크기) */ q = 0; private good = 0; private moved = -Infinity; private up = -Infinity; /** 막 올려서 지켜보는 중 */ private trial = false; private hold = 12000; private late = 0;
  get k(): number { return STEPS[this.q]!.k; } get skip(): number { return STEPS[this.q]!.skip; }
  /** 1초에 한 번 부른다. got: 초당 그린 장수, fps: 걸러 그리지 않을 때 그려야 할 장수, cost: 한 장에 든 평균 시간. 단계가 바뀌었으면 true */
  second(now: number, got: number, fps: number, cost: number): boolean {
    /* 1초에 센 장수는 앞뒤로 한 장쯤 어긋나므로 그만큼은 봐준다 */ const want = fps / this.skip, room = 1000 / want, slow = got < want * 0.82 - 0.5; this.late = slow ? this.late + 1 : 0; if (now - this.up >= 6000) this.trial = false;
    /* 그리는 일이 무거운 것이 분명하면 곧바로, 까닭을 모르고 한 번 밀린 것이면 한 번 더 지켜본다 */ const heavy = cost > room || (cost > room * 0.65 && got < want * 0.92);
    /* 막 올렸는데 밀리면 괜찮았던 앞 단계로 돌아가고, 다음에는 두 배로 오래 기다렸다 올린다(오르내림이 눈에 띄지 않게) */ if (this.trial && (slow || heavy)) { this.trial = false; this.hold = Math.min(this.hold * 2, 180000); this.good = this.late = 0; this.q++; this.moved = now; return true; }
    if (heavy || this.late >= 2) {
      this.good = 0; this.late = 0; if (this.q >= STEPS.length - 1) return false;
      /* 얼마나 밀렸는지로 알맞은 단계를 바로 고른다: 드는 시간은 화소 수에 비례한다고 보고, 화면 갱신에 맞추느라 버리는 틈까지 남긴다. 걸러 그리기는 크기를 다 줄인 다음에만 */ const fit = Math.min((got / want) * 0.9, (room * 0.62) / Math.max(cost, 0.01)); let n = this.q + 1; while (n < SMALL && (STEPS[n]!.k / this.k) ** 2 > fit) n++; this.q = n; this.moved = now; return true;
    }
    if (got <= want * 0.95 - 0.8) { this.good = 0; return false; } this.good++; if (this.q === 0) { if (now - this.up > 30000) this.hold = 12000; return false; }
    /* 올렸을 때 들 시간을 미리 셈해, 넉넉할 때만 올린다 */ const to = STEPS[this.q - 1]!; if (this.good < 5 || now - this.moved < this.hold || cost * (to.k / this.k) ** 2 > (1000 / fps) * to.skip * 0.6) return false;
    this.q--; this.good = 0; this.trial = true; this.moved = this.up = now; return true;
  }
}
