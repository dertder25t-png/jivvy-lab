import { useEffect, useState } from "react";
import { fetchProduct } from "./api";
import type { Product } from "./types";

export function ProductView({ sku }: { sku: string }) {
  const [product, setProduct] = useState<Product | null>(null);

  useEffect(() => {
    fetchProduct(sku).then(setProduct);
  }, [sku]);

  if (!product) return <p>Loading…</p>;
  return (
    <article>
      <h2>{product.title}</h2>
      <p>Status: {product.stock.status}</p>
    </article>
  );
}
