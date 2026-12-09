import { useEffect, useState } from "react";
import { fetchProduct } from "./api";
import type { Product } from "./types";

type State = { kind: "loading" } | { kind: "ok"; product: Product } | { kind: "invalid" } | { kind: "failed" };

export function ProductView({ sku }: { sku: string }) {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let cancelled = false;
    setState({ kind: "loading" });
    fetchProduct(sku).then(
      (product) => {
        if (!cancelled) setState(product === null ? { kind: "invalid" } : { kind: "ok", product });
      },
      () => {
        if (!cancelled) setState({ kind: "failed" });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [sku]);

  if (state.kind === "loading") return <p>Loading…</p>;
  if (state.kind === "invalid") return <p role="alert">Invalid product data</p>;
  if (state.kind === "failed") return <p role="alert">Failed to load product</p>;
  const { product } = state;
  const total = product.stock.history.reduce((a, b) => a + b, 0);
  return (
    <article>
      <h2>{product.title}</h2>
      <p>Status: {product.stock.status}</p>
      <p>Total: {total}</p>
    </article>
  );
}
