"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Product } from "@/lib/products";

export function ProductDetail({ id }: { id: string }) {
  const [product, setProduct] = useState<Product | null>(null); const [error, setError] = useState("");
  useEffect(() => { void api<Product>(`advertiser/products/${encodeURIComponent(id)}/`).then(setProduct).catch(caught => setError(caught instanceof Error ? caught.message : "제품을 불러오지 못했어요.")); }, [id]);
  if (error) return <div className="notice" role="alert"><p>{error}</p><Link className="text-link" href="/advertiser">내 광고로 돌아가기</Link></div>;
  if (!product) return <p role="status">제품을 불러오는 중…</p>;
  return <><div className="account-heading"><div><h1>{product.name || "접수한 제품"}</h1><p>운영팀 검토 상태와 공개 안내를 확인하세요.</p></div><span className={`status status-${product.status}`}>{product.status_label}</span></div><section className="detail-list"><dl><div><dt>제품 주소</dt><dd><a href={product.url} rel="noreferrer" target="_blank">{product.url}</a></dd></div><div><dt>현재 상태</dt><dd>{product.status_label}</dd></div><div><dt>제출일</dt><dd>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "long" }).format(new Date(product.created_at))}</dd></div><div><dt>운영팀 안내</dt><dd className="operator-note">{product.public_note || "운영팀의 검토를 기다리고 있어요."}</dd></div></dl></section><Link className="text-link" href="/advertiser">내 광고로 돌아가기</Link></>;
}
