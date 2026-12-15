import { useCallback, useEffect, useRef, useState } from "react";

// 화면 데이터 불러오기. deps(실시간 tick 포함)가 바뀌면 다시 불러오되,
// 이벤트가 몰리면 400ms 안의 요청은 한 번으로 묶는다.
export function useData<T>(load: () => Promise<T>, deps: unknown[], onError: (e: unknown) => void) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const loader = useRef(load);
  const errors = useRef(onError);
  useEffect(() => {
    loader.current = load;
    errors.current = onError;
  });

  const reload = useCallback(() => {
    setLoading(true);
    return loader
      .current()
      .then((value) => setData(value))
      .catch((error) => errors.current(error))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(reload, 120);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, loading, reload, setData };
}
