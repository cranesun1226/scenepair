export type Product = { id: string; url: string; name: string; status: string; status_label: string; public_note: string; created_at: string; updated_at: string };
export type ProductList = { count: number; next: number | null; previous: number | null; results: Product[] };
