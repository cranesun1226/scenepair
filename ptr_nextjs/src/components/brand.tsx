import Image from "next/image";
import symbol from "../../public/brand/symbol-color.png";
import wordmark from "../../public/brand/wordmark.webp";

/** 병기는 별도 이미지를 합성하지 않고 CSS로 비례와 간격을 관리한다. */
export function Brand({
  variant,
  className = "",
  decorative = false,
  priority = false,
}: {
  variant: "symbol" | "wordmark" | "combined";
  className?: string;
  decorative?: boolean;
  priority?: boolean;
}) {
  return (
    <span
      className={`brand brand--${variant} ${className}`}
      role={decorative ? undefined : "img"}
      aria-label={decorative ? undefined : "포투런"}
      aria-hidden={decorative || undefined}
    >
      {variant !== "wordmark" ? (
        <Image src={symbol} alt="" className="brand-symbol" sizes="48px" priority={priority} />
      ) : null}
      {variant !== "symbol" ? (
        <Image src={wordmark} alt="" className="brand-wordmark" sizes="160px" priority={priority} />
      ) : null}
    </span>
  );
}
