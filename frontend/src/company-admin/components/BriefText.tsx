// 센터장 글과 지난 브리핑 창. 기업 홈과 센터장 화면이 함께 쓴다.
import { now, nowMs } from "../clock";
import { BRIEF_KIND, briefs, briefTime } from "../briefs";
import { deptText } from "../format";
import { DEPT_KEYS, DEPT_NAME, kstDay } from "../homeData";
import { Modal, Say } from "../ui";
import { useData } from "../useData";

/** 센터장 글에서 형광펜을 칠할 숫자. 0건이면 칠하지 않는다 */
const ALERT =
  /(급함 [1-9]\d*|클레임 [1-9]\d*|비속어 검토 [1-9]\d*건|멈춘 견적 [1-9]\d*건|부족 [1-9]\d*종|승인 대기 발주서 [1-9]\d*건)/;

// 예전에 저장한 브리핑에는 "센터장 판단: "으로 적혀 있다
const JUDGEMENT = /^센터장(?: 판단)?: /;

/** 사실 하나가 줄 중간에서 잘리지 않게 나누는 곳: 괄호 밖의 쉼표 뒤와 문장 뒤 */
const FACT = /(?<=,) (?![^(]*\))|(?<=[가-힣)]\.) /;

/** 센터장 글을 부서마다 한 줄로 나눠, 부서 이름과 살펴볼 숫자에 그 부서 색을 칠한다. 센터장의 말은 맨 위에 따로 둔다 */
export function BriefText({ text, deptOnly }: { text: string; deptOnly?: boolean }) {
  return (
    <>
      {deptText(text)
        .split("\n")
        .map((line, i) => {
          if (JUDGEMENT.test(line))
            return (
              <span key={i} className="judgement">
                <b>센터장</b>
                <Say>{line.replace(JUDGEMENT, "")}</Say>
              </span>
            );
          const key = DEPT_KEYS.find((k) => line.startsWith(`${DEPT_NAME[k]}: `));
          if (!key)
            return deptOnly ? null : (
              <span key={i} className={line.startsWith("- ") ? "plainline item" : "plainline"}>
                {line.startsWith("- ") ? (
                  line
                    .slice(2)
                    .split(FACT)
                    .map((fact, n) => (
                      <span key={n} className="fact">
                        {fact}{" "}
                      </span>
                    ))
                ) : (
                  <Say>{line}</Say>
                )}
              </span>
            );
          return (
            <span key={i} className="deptline">
              <mark className={key}>{DEPT_NAME[key]}</mark>
              <span>
                {line
                  .slice(DEPT_NAME[key].length + 2)
                  .split(FACT)
                  .map((fact, n) => (
                    <span key={n} className="fact">
                      {fact.split(ALERT).map((part, j) =>
                        j % 2 ? (
                          <mark key={j} className={key}>
                            {part}
                          </mark>
                        ) : (
                          part
                        ),
                      )}{" "}
                    </span>
                  ))}
              </span>
            </span>
          );
        })}
    </>
  );
}

function dayName(day: string): string {
  if (day === kstDay(now())) return "오늘";
  if (day === kstDay(new Date(nowMs() - 86400_000))) return "어제";
  const [, month, date] = day.split("-").map(Number);
  return `${month}월 ${date}일`;
}

/** 지난 브리핑: 날짜마다 묶고, 누르면 그때 글을 그대로 펼친다 */
export function PastBriefs({
  onClose,
  onError,
}: {
  onClose: () => void;
  onError: (error: unknown) => void;
}) {
  const { data } = useData(briefs.past, [], onError);
  const days = [...new Set(data?.map((b) => kstDay(b.at)))];
  return (
    <Modal title="지난 브리핑" onClose={onClose} wide>
      <div className="pastbriefs">
        {!data && <p>불러오는 중…</p>}
        {data && !data.length && <p>아직 저장된 브리핑이 없습니다.</p>}
        {days.map((day) => (
          <section key={day}>
            <h3>{dayName(day)}</h3>
            {data
              ?.filter((b) => kstDay(b.at) === day)
              .map((b) => (
                <details key={b.briefing_id} open={b === data[0]}>
                  <summary>
                    <span className={`chip ${b.kind === "request" ? "blue" : "gray"}`}>
                      {BRIEF_KIND[b.kind]}
                    </span>
                    {briefTime(b.at)}
                    {b.kind === "request" && <small>{b.made_by} 요청</small>}
                  </summary>
                  <div className="brieftext">
                    <BriefText text={b.text} />
                  </div>
                </details>
              ))}
          </section>
        ))}
      </div>
    </Modal>
  );
}
