/** 말로 한 부탁을 읽을 때 같이 쓰는 조각. 질문, 가정, 거절은 부탁으로 보지 않습니다. */

/** 받아쓴 글은 문장 부호가 들쭉날쭉해 없애고 봅니다. 숫자 사이의 점(1.5)은 남깁니다. */
export const plainText = (message: string) =>
  message
    .normalize("NFKC")
    .toLowerCase()
    .replace(/(?<!\d)\.|\.(?!\d)|[!?~…"'“”‘’]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();

const WANT = "고\\s*싶(?:어(?!\\s*[지하])|은데|습니다|다|네|거든)[가-힣]*";
const GIVE =
  "\\s*(?:줘(?!야)|줄래|줄\\s*수\\s*있|주(?:세요|라|실래|실\\s*수\\s*있|시겠|십시오|시면)|달라)[가-힣]*";
const TRY = "\\s*(?:볼래|볼게|볼께|보자|보고\\s*싶)[가-힣]*";
const WILL =
  "(?:(?:래|게|께)요?(?![가-힣])|\\s*거(?:야|예요|에요)|\\s*수\\s*있(?:어|나|을까|죠|습니까)[가-힣]*)";

/**
 * 부탁하는 끝맺음만 받습니다("바꾸고 싶어", "바꿀래", "바꿔 줘"). "바꾸면", "바꿔야 해?"는 질문입니다.
 * 같은 동사를 세 꼴로 넘깁니다: 바꾸(고 싶어) · 바꿔(줘) · 바꿀(래).
 */
export const asking = (stem: string, joined: string, future: string) =>
  `(?:(?:${stem})(?:${WANT}|자(?![가-힣])|겠[가-힣]*)|(?:${joined})(?:${GIVE}|${TRY}|야겠[가-힣]*)|(?:${future})${WILL})`;

/** 묻거나 가정하는 말. 화면을 움직이지 않고 상담 직원에게 보냅니다. */
export const QUESTION =
  /만약|라면|다면|려면|하면(?!\s*(?:좋겠|될\s*[것거]))|(?<!했)으면(?!\s*좋겠)|얼마|뭐|뭘|무엇|무슨|어떤|어느|어때|어떨|어떻게|언제|왜|차이|비교|가능|될까|되나|되죠|돼요?$|충분|부족|괜찮(?:을|나|은)|모르|고민|까요?$|나요?$|는지|인지|은가요?$|인가요?$|는가요?$/;

const YES =
  "네|넵|넹|예|응|어|엉|그래요?|그럼요?|좋아요?|좋습니다|맞아요?|맞습니다|오케이|ok|okay|콜|그렇게\\s*(?:해|하)[가-힣]*(?:\\s*(?:줘|주세요))?";
const NO = "아니(?:요|오|야)?|아뇨|아냐|싫어요?|별로(?:예요|야|네요?)?|노";
/** "네", "응 좋아"처럼 대답뿐인 말. */
export const agrees = (text: string) =>
  new RegExp(`^(?:(?:${YES})(?:\\s+|$))+$`).test(plainText(text).replace(/,/g, " "));
export const refuses = (text: string) =>
  new RegExp(`^(?:(?:${NO})(?:\\s+|$))+$`).test(plainText(text).replace(/,/g, " "));

/** 알아들은 말을 뺀 나머지가 군말뿐인지 봅니다. */
export const onlyFiller = (rest: string, filler: RegExp) =>
  rest.split(/[\s,·/-]+/).every((word) => !word || filler.test(word));
