import { useEffect, useState } from "react";

type LooseState<T> = { status: "loading" } | { status: "success"; data: T } | { status: "error"; error: unknown };

export function useResource<T>(fetcher: () => Promise<T>, deps: readonly unknown[]): LooseState<T> {
  const [state, setState] = useState<LooseState<T>>({ status: "loading" });
  useEffect(() => {
    setState({ status: "loading" });
    fetcher().then(
      (data) => setState({ status: "success", data }),
      (error: unknown) => setState({ status: "error", error }),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}
