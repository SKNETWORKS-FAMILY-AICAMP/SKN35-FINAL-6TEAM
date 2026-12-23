import { categoryBudget, type ConsultEvent, type ConsultState } from "./state";
import { hypothetical } from "./quoteIntake";
import { CATEGORIES, CATEGORY_LABELS, won, type Category } from "./types";

export const UPGRADE_NOTE = "현재 선택 부품보다 성능이 높은 후보";

function quoteBalance(total: number, gap: number): string {
  const label = `견적 합계는 ${won(total)}`;
  if (gap === 0) return `${label}으로 예산에 딱 맞아요.`;
  return gap > 0
    ? `${label}, 잔액은 ${won(gap)}이에요.`
    : `${label}으로 예산보다 ${won(-gap)} 초과했어요.`;
}

/** 시연용 견적은 서버 세션이 없으므로 화면에 표시한 견적 금액을 사용한다. */
export function demoQuoteAnswer(state: ConsultState, message: string): string | null {
  const quote = state.quotes.at(-1);
  if (!state.survey || quote?.status !== "DRAFT" || state.quotePending || state.savePending)
    return null;
  const question = message.replace(/\s+/g, "");
  if (
    !/^(?:현재|지금)?(?:(?:견적(?:합계|금액)?|총액|합계|잔액|남은예산|잔여예산|예산잔액)[은는이가을를]?(?:얼마(?:야|예요|에요|죠|인가요)?|알려줘|알려주세요)|(?:예산[이가은는]?)?얼마나?남(?:았어|았어요|았지|았죠|았나요|아))[?？!.]*$/.test(
      question,
    )
  )
    return null;
  return quoteBalance(quote.total_amount, state.survey.budget - quote.total_amount);
}

/** 이미 고른 부품을 다시 고르겠다는 말 한 마디. */
export interface PartRevisit {
  category: Category;
  /** 함께 말한 다른 부품. "CPU랑 그래픽카드 바꾸고 싶어"처럼 여럿이면 앞 단계부터 봅니다. */
  others: Category[];
  /** 부품만 말했으면 true. "더 싼 CPU로 바꿔 줘"처럼 조건이 붙으면 상담 서버에도 보내야 합니다. */
  plain: boolean;
  upgrade?: true;
}

/** 탭을 누른 것과 같은 화면 동작과 대화 칸에 적을 답. events 가 비면 화면은 그대로입니다. */
export interface RevisitMove {
  events: ConsultEvent[];
  reply: string;
}

// 짧은 말은 다른 낱말 안에 들어 있을 때가 많습니다(프로그램, 키보드, 하드웨어, 파워포인트).
const START = "(?<![가-힣a-z0-9])";
const latin = (words: string) => `(?<![a-z0-9])(?:${words})(?![a-z0-9])`;
const PART_WORDS: [Category, string][] = [
  // "CPU 쿨러"는 CPU 가 아니라 쿨러입니다. 먼저 찾습니다.
  ["cooler", "(?:(?:cpu|[씨시]피유|케이스)\\s*)?쿨러|케이스\\s*팬"],
  ["cpu", `${latin("cpu")}|[씨시]\\s?피\\s?유|프로세서`],
  ["motherboard", `메인\\s*보드|마더\\s*보드|${START}(?:메보|보드(?!\\s*게임))`],
  [
    "gpu",
    `${latin("gpu|vga|vram")}|[지쥐]\\s?피\\s?유|(?:그래픽|비디오)\\s*(?:메모리|램)|그래픽\\s*카드|글카|` +
      "그래픽(?!\\s*(?:작업|디자인|옵션|설정|품질|프로그램|툴|용))",
  ],
  ["ram", `${latin("ram")}|${START}(?:램(?!프)|메모리)`],
  [
    "storage",
    `${latin("ssd|hdd")}|에스에스디|저장\\s*장치|스토리지|${START}하드(?!웨어|코어|한|하)(?:\\s*디스크)?`,
  ],
  [
    "psu",
    `${latin("psu")}|${START}파워(?!풀|\\s*(?:유저|포인트))(?:\\s*서플라이)?|전원\\s*(?:공급\\s*)?장치`,
  ],
  ["case", `${START}케이스`],
];
const MENTION = new RegExp(
  `(?:${PART_WORDS.map(([category, words]) => `(?<${category}>${words})`).join("|")})` +
    "(?:\\s*(?<particle>이랑|랑|하고|부터|으로|로|를|을|는|은|가|이|도|만|와|과)(?![가-힣]))?",
  "g",
);

// "바꾸고 싶어 · 바꿀래 · 바꿔 줘"처럼 부탁하는 끝맺음만 받습니다. "바꾸면", "바꿔야 해?"는 질문입니다.
const WANT = "고\\s*싶(?:어(?!\\s*[지하])|은데|습니다|다|네|거든)[가-힣]*";
const GIVE =
  "\\s*(?:줘(?!야)|줄래|줄\\s*수\\s*있|주(?:세요|라|실래|실\\s*수\\s*있|시겠|십시오|시면)|달라)[가-힣]*";
const TRY = "\\s*(?:볼래|볼게|볼께|보자|보고\\s*싶)[가-힣]*";
const WILL =
  "(?:(?:래|게|께)요?(?![가-힣])|\\s*거(?:야|예요|에요)|\\s*수\\s*있(?:어|나|을까|죠|습니까)[가-힣]*)";
const asking = (stem: string, joined: string, future: string) =>
  `(?:(?:${stem})(?:${WANT}|자(?![가-힣])|겠[가-힣]*)|(?:${joined})(?:${GIVE}|${TRY}|야겠[가-힣]*)|(?:${future})${WILL})`;
const PICK = asking("고르|선택하|보", "골라|선택해|보여|추천해|찾아|뽑아", "고를|선택할|볼");
const UPGRADE = new RegExp(
  "(?:성능|사양|등급|프레임)(?:을|를)?\\s*(?:좀\\s*|더\\s*)*" +
    asking("높이|올리|향상시키|강화하", "높여|올려|향상시켜|강화해", "높일|올릴") +
    "|(?:성능[이가]?\\s*)?(?:더\\s*(?:좋은|높은|나은)|한\\s*단계\\s*위|상위)\\s*(?:걸로|거|제품|모델|후보|부품)?\\s*(?:으로\\s*)?(?:추천해|보여|바꿔|찾아)\\s*(?:줘|주세요|줄래)" +
    "|(?:업그레이드|업글|성능\\s*향상)\\s*(?:해\\s*(?:줘|주세요|보자)|하고\\s*싶어|하자)",
);
const KIND = "(?:걸|거|것|제품|모델|후보|종류|부품)(?:으?로|를|을|도)?";
const INTENT = new RegExp(
  [
    asking("바꾸|변경하|교체하", "바꿔|바꾸어|변경해|교체해", "바꿀|변경할|교체할"),
    "(?:바꿔|변경해|교체해)(?:도\\s*(?:돼|되|될)[가-힣]*|라?(?=\\s*$))",
    "(?:변경|교체)(?:이?요)?(?=\\s*$)",
    `다시\\s*(?:한\\s*번\\s*|좀\\s*)?${PICK}`,
    `다른(?:\\s*${KIND})?\\s*(?:좀\\s*)?(?:${PICK}|${asking("하", "해", "할")})`,
    `다른\\s*${KIND}요?(?=\\s*$)`,
    asking("되?돌아가|이동하", "되?돌아가|이동해", "되?돌아갈|이동할"),
    "되?돌아가요?(?=\\s*$)",
  ].join("|"),
  "g",
);
const DECLINED =
  /만약|말아|하지\s*마|(?:바꾸|변경하|교체하|고르)지|안\s*(?:바|변경|교체)|싶지\s*않|변경\s*없이|적\s*없|취소(?!\s*하고)|.\s*아니(?:야|라|에요|예요)/;
/** "CPU는 그대로 두고", "CPU 말고"의 CPU 는 고칠 부품이 아닙니다. */
const KEPT =
  /^\s*(?:말고|그대로\s*(?:두고|놔두고|놓고|하고|가고|유지하고)|유지하고|(?:좋|괜찮)은데|마음에\s*드는데|됐고)/;

// 부품과 부탁을 빼고 이런 말만 남으면 조건이 붙지 않은 요청입니다.
const ASIDE =
  /(?:마음|맘)에\s*안\s*들[가-힣]*|어떻게\s*(?:하면|해야|해|하지|하나|하죠|할)[가-힣]*(?:\s*(?:돼|되|하|좋)[가-힣]*)*|(?:추천|후보)(?:을|를|도)?\s*(?:좀\s*)?(?:해|보여)?\s*(?:줘|주세요|부탁[가-힣]*)|생각해\s*보니까?/g;
const FILLER = new RegExp(
  `^(?:${[
    "아|어|음|흠|저기요?|네|넵|예|응|그럼|그러면|근데|그런데|그리고|아니(?:야|요)?|잠깐만?|잠시만|미안(?:한데)?|죄송(?:한데|하지만)",
    "그냥|좀|조금|혹시|이제|일단|먼저|우선|다시|다른|역시|아무래도|갑자기|지금|방금|아까|처음에?|전에|앞에서?|빨리|얼른|한번|취소하고",
    "(?:부품|제품|모델|종류|후보|목록|선택|단계|화면|탭|걸|거|것)(?:으로|로|를|을|은|는|도)?",
    "고른|골랐던|선택한|선택했던|담은|담았던|정한|이|그|저|내|제",
    "으로|로|를|을|는|은|가|도|만|요",
    "했잖아요?|했는데요?|했어요?|했거든요?|가능(?:해요?|할까요?|한가요)|될까요?|돼요?|되나요?|별로(?:야|예요|라서?)?",
    "부탁(?:해요?|드려요|드립니다|합니다)",
  ].join("|")})$`,
);

/** 부품을 다시 고르겠다고 분명히 부탁한 말만 읽습니다. 질문, 가정, 거절은 대화로 남깁니다. */
export function partRevisit(message: string, inDraft = false): PartRevisit | null {
  const text = message
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[.!?~…"'“”‘’]+/g, " ")
    .trim();
  if (DECLINED.test(text)) return null;

  const asked: { category: Category; particle: string }[] = [];
  const kept: Category[] = [];
  let rest = "";
  let from = 0;
  for (const match of text.matchAll(MENTION)) {
    const groups = match.groups!;
    const category = CATEGORIES.find((entry) => groups[entry])!;
    let end = match.index + match[0].length;
    const after = text.slice(end);
    // 예산은 부품이 아니라 금액을 바꾸는 말이라 예산 화면과 designRevision 이 맡습니다.
    if (/^\s*예산/.test(after)) return null;
    // "메인보드에 맞는 CPU"의 메인보드는 고칠 부품이 아니라 조건입니다.
    if (!groups.particle && /^(?:에|의|보다|처럼|용)/.test(after)) continue;
    const clause = KEPT.exec(after);
    if (clause) {
      kept.push(category);
      end += clause[0].length;
    } else asked.push({ category, particle: groups.particle ?? "" });
    rest += `${text.slice(from, match.index)} `;
    from = end;
  }
  rest += text.slice(from);
  // 견적에서 부품 이름만 부르는 것은 해당 탭을 누르는 동작과 같다.
  if (inDraft && asked.length === 1 && !kept.length && !hypothetical.test(text)) {
    const { category } = asked[0];
    const command = rest.replace(/\s+/g, "");
    if (
      (!command && !/[?？]/.test(message)) ||
      /^(?:선택)?(?:화면|탭|후보|목록)?(?:으로|로|을|를)?(?:보여줘|보여주세요|열어줘|열어주세요|추천해줘|추천해주세요|가자|가줘)$/.test(
        command,
      ) ||
      (category === "storage" &&
        (UPGRADE.test(rest) ||
          /^용량을?(?:좀|더)?(?:늘려줘|늘려주세요|늘리자|늘리고싶어)$/.test(command)))
    )
      return { category, others: [], plain: true };
  }
  // 성능 상향은 금액 변경이나 추천 수락이 아니다. 여러 부품을 말하면 언급한 순서를 지킨다.
  if (
    UPGRADE.test(rest.trim()) &&
    !hypothetical.test(text) &&
    !/안\s*(?:올|높|업)|(?:올리|높이|원하)지|필요\s*없|말고\s*$|예산을?\s*(?:올|높)/.test(text) &&
    asked.length &&
    asked.every(({ category }) => category === "gpu" || category === "cpu")
  ) {
    const [category, ...others] = [...new Set(asked.map((item) => item.category))];
    return { category, others, plain: true, upgrade: true };
  }
  // "이 CPU 말고 다른 걸로 바꿔 줘"처럼 부품이 하나뿐이면 그 부품을 바꾸려는 말입니다.
  if (!asked.length && kept.length === 1) asked.push({ category: kept[0], particle: "" });
  const left = rest.replace(INTENT, " ");
  if (!asked.length || left === rest) return null;

  const plain = left
    .replace(ASIDE, " ")
    .split(/[\s,·]+/)
    .every((word) => !word || FILLER.test(word));
  const [category, ...others] = CATEGORIES.filter((entry) =>
    asked.some((item) => item.category === entry),
  );
  if (plain || !others.length) return { category, others, plain };
  // 조건까지 붙은 말에 부품이 여럿이면 "~를"이나 "~로"가 붙은 마지막 부품만 고칠 대상으로 봅니다.
  const target = asked.findLast(({ particle }) => /^(?:를|을|으로|로|만)$/.test(particle));
  return target ? { category: target.category, others: [], plain } : null;
}

/** 라벨 가운데 받침으로 끝나는 것은 RAM(램)뿐입니다. */
const withParticle = (category: Category, closed: string, open: string) =>
  CATEGORY_LABELS[category] + (category === "ram" ? closed : open);

/** 지금 구성에서 부품을 바꾸면 다시 맞춰 봐야 하는 뒤 단계 부품. */
function recheckNote(category: Category, later: Category[]): string {
  if (!later.length) return "";
  const names =
    later.length > 2
      ? `뒤에 고른 부품 ${later.length}개도`
      : [...later.slice(0, -1).map((step) => withParticle(step, "과", "와")), ""].join(" ") +
        `${CATEGORY_LABELS[later.at(-1)!]}도`;
  return ` 다른 ${withParticle(category, "으로", "로")} 바꾸시면 ${names} 맞는지 다시 확인해요.`;
}

/**
 * 지금 화면에서 그 부품을 다시 고르려면 무엇을 눌러야 하는지 정합니다.
 * 탭이나 견적의 변경 단추를 누를 수 없는 때는 화면을 움직이지 않고 이유만 답합니다.
 */
export function revisitMove(
  state: ConsultState,
  { category, others, upgrade }: Pick<PartRevisit, "category" | "others" | "upgrade">,
): RevisitMove | null {
  if (
    !state.plan ||
    state.receipt ||
    state.savePending ||
    !["selection", "budget", "quote"].includes(state.screen)
  )
    return null;
  const label = CATEGORY_LABELS[category];
  const stay = (reply: string): RevisitMove => ({ events: [], reply });
  const quote = state.quotes.at(-1);
  if (upgrade && !quote) return null;
  if (upgrade && quote?.status !== "DRAFT")
    return stay("승인 전 견적에서만 상향 후보를 조회할 수 있어요.");
  const index = state.plan.steps.indexOf(category);
  if (index === -1)
    return stay(
      `이번 교체 설계에는 ${withParticle(category, "이", "가")} 들어 있지 않아요. 설문에서 교체할 부품을 다시 확인해 주세요.`,
    );
  if (state.quotePending)
    return stay(
      `지금 고르신 부품으로 견적을 만들고 있어요. 견적이 나온 뒤에 ${withParticle(category, "을", "를")} 바꿀 수 있어요.`,
    );

  const onBudget = state.screen === "budget";
  const shown = `${label} 후보를 다시 보여 드릴게요.`;
  const next = others.length
    ? ` ${withParticle(others[0], "은", "는")} ${withParticle(category, "을", "를")} 고르신 뒤에 말씀해 주세요.`
    : "";
  // 예산 화면은 제안을 적용하기 전까지 아무것도 바꾸지 않으므로 접고 움직입니다.
  const events: ConsultEvent[] = onBudget ? [{ type: "REJECT_BUDGET", spoken: true }] : [];

  if (state.screen === "quote" || state.editingCategory) {
    if (upgrade && quote && state.survey) {
      if (!state.selected[category]) return stay("현재 견적에서 비교할 부품을 찾지 못했어요.");
      const alreadyOpen =
        state.editingCategory === category && state.conditions.note === UPGRADE_NOTE && !onBudget;
      if (!alreadyOpen) {
        if (state.editingCategory) events.push({ type: "CANCEL_EDIT", spoken: true });
        events.push({ type: "EDIT_QUOTE", category, note: UPGRADE_NOTE, spoken: true });
      }
      const gap = state.survey.budget - quote.total_amount;
      const limits: string[] = [];
      // 같은 잔액을 두 번 지출하지 않도록 한 부품씩 교체하는 경우만 비교한다.
      for (const role of [category, ...others]) {
        const part = state.selected[role];
        if (!part || !state.plan.steps.includes(role)) continue;
        const line = quote.items?.find((i) => i.category === role && i.part_id === part.part_id);
        if (!line || line.quantity !== 1 || line.unit_price <= 0) continue;
        const available = Math.min(
          line.unit_price + gap,
          categoryBudget(state.survey, state.plan, state.selected, role),
        );
        if (available > 0) limits.push(`${CATEGORY_LABELS[role]} 최대 ${won(available)}`);
      }
      const comparison = limits.length ? ` 하나만 바꾸면 ${limits.join(" 또는 ")}까지예요.` : "";
      const action = alreadyOpen
        ? `지금 ${label} 상향 후보를 보고 있어요.`
        : `${label} 상향 후보를 확인할게요.`;
      return {
        events,
        reply: `${quoteBalance(quote.total_amount, gap)}${comparison} ${action} 선택 전까지 원래 견적을 유지해요.`,
      };
    }
    if (state.editingCategory !== category) {
      if (state.editingCategory) events.push({ type: "CANCEL_EDIT", spoken: true });
      events.push({ type: "EDIT_QUOTE", category, spoken: true });
    } else if (!onBudget)
      return stay(`지금 ${label} 후보를 보고 계세요. 화면에서 바꿀 제품을 골라 주세요.`);
    return { events, reply: `${shown} 다른 제품을 고르시면 견적을 새로 만들어요.${next}` };
  }

  const current = state.plan.steps[state.stepIndex];
  if (category !== current && !state.selected[category])
    return stay(
      `아직 ${withParticle(category, "을", "를")} 고르기 전이에요. 지금은 ${withParticle(current, "을", "를")} 고르는 차례예요.`,
    );
  if (category === current && state.awaitingSelection)
    return onBudget
      ? { events, reply: shown }
      : stay(`지금 ${label} 후보를 보고 계세요. 화면에서 마음에 드는 제품을 골라 주세요.`);
  const later = state.plan.steps.slice(index + 1).filter((step) => state.selected[step]);
  return {
    events: [...events, { type: "VISIT_STEP", index, spoken: true }],
    reply: `${shown} 고르신 부품은 그대로 두었어요.${recheckNote(category, later)}${next}`,
  };
}
