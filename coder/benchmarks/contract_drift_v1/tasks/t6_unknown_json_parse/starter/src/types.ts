export const PRODUCT_STATUSES = ["active", "preorder", "discontinued"] as const;
export type ProductStatus = (typeof PRODUCT_STATUSES)[number];

export interface Stock {
  status: ProductStatus;
  history: number[];
}

export interface Product {
  sku: string;
  title: string;
  stock: Stock;
}
