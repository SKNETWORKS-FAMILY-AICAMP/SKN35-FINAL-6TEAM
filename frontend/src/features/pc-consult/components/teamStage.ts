import { useCallback, useEffect, useState } from "react";

export const TEAMS = [
  {
    key: "consultation",
    name: "상담팀",
    word: "상담",
    detail: "용도와 예산을 듣고, 필요한 조건을 함께 정리해요.",
    hair: "#4d4237",
    skin: "#e9c5a6",
  },
  {
    key: "design",
    name: "설계·분석팀",
    word: "설계",
    detail: "기업의 상품과 판매 정책에서 조건에 맞는 구성을 찾아요.",
    hair: "#55504e",
    skin: "#e4bb9b",
  },
  {
    key: "validation",
    name: "검증팀",
    word: "검증",
    detail: "부품 간 호환성을 확인하고, 추가 확인이 필요한 점을 알려 드려요.",
    hair: "#3c3f47",
    skin: "#e4c4ad",
  },
  {
    key: "quotation",
    name: "견적·주문팀",
    word: "견적",
    detail: "선택한 부품과 가격을 견적서로 정리하고, 고객의 승인을 기다려요.",
    hair: "#574237",
    skin: "#edccaa",
  },
] as const;

export type TeamKey = (typeof TEAMS)[number]["key"];

/** 가구 판매점에서 하는 일. 상담과 배치 계산은 실제 화면과 같은 범위만 적는다 */
export const INTERIOR_DETAILS: Record<TeamKey, string> = {
  consultation: "방 크기와 예산을 듣고, 필요한 가구를 함께 정리해요.",
  design: "판매점 상품 가운데 방에 들어가는 것을 크기로 찾아요.",
  validation: "겹치는 가구와 막히는 문, 지나다닐 폭을 확인해요.",
  quotation: "고른 가구와 가격을 견적으로 정리하고, 고객의 확인을 기다려요.",
};

export type Point = { x: number; y: number };
interface StageState {
  selected: TeamKey;
  previous: TeamKey | null;
  wipe: number;
  at: Point;
  autos: number;
}
const AUTO_LIMIT = 7;
export const AUTO_EVERY = 4600;

/** 팀 고르기 상태. 바탕색 판(TeamField)과 무대(WelcomeStage)가 같은 상태를 본다 */
export function useTeamStage() {
  const [state, setState] = useState<StageState>({
    selected: "consultation",
    previous: null,
    wipe: 0,
    at: { x: 50, y: 66 },
    autos: 0,
  });
  const [paused, setPaused] = useState(false);
  const [touched, setTouched] = useState(false);
  const [reduced, setReduced] = useState(
    () => window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );

  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => setReduced(query.matches);
    query.addEventListener("change", sync);
    return () => query.removeEventListener("change", sync);
  }, []);
  // 로그인 칸을 만지기 시작하면 자동으로 넘어가던 것을 멈춘다
  useEffect(() => {
    const stop = (event: FocusEvent) => {
      if ((event.target as Element | null)?.closest?.(".pc-login")) setTouched(true);
    };
    document.addEventListener("focusin", stop);
    return () => document.removeEventListener("focusin", stop);
  }, []);

  const select = useCallback((key: TeamKey, at: Point, auto = false) => {
    if (!auto) setTouched(true);
    setState((s) =>
      s.selected === key
        ? s
        : {
            selected: key,
            previous: s.selected,
            wipe: s.wipe + 1,
            at,
            autos: s.autos + (auto ? 1 : 0),
          },
    );
  }, []);

  return {
    ...state,
    paused,
    setPaused,
    touched,
    select,
    autoplay: !paused && !touched && !reduced && state.autos < AUTO_LIMIT,
  };
}
export type TeamStage = ReturnType<typeof useTeamStage>;
