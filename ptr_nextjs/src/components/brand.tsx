import Image from "next/image";
import symbol from "../../public/brand/symbol-color.png";
import symbolLime from "../../public/brand/symbol-lime.png";
import wordmark from "../../public/brand/wordmark.webp";
import wordmarkReverse from "../../public/brand/wordmark-reverse.png";

/** 병기는 별도 이미지를 합성하지 않고 CSS로 비례와 간격을 관리한다. 어두운 면에는 reverse를 쓴다.
 *  스타일이 적용되기 전에도 원본 크기로 번지지 않도록 표시 크기를 속성으로 둔다. */
export function Brand({
  variant,
  tone = "default",
  className = "",
  decorative = false,
  priority = false,
}: {
  variant: "symbol" | "wordmark" | "combined";
  tone?: "default" | "reverse";
  className?: string;
  decorative?: boolean;
  priority?: boolean;
}) {
  const reverse = tone === "reverse";
  return (
    <span
      className={`brand brand--${variant} ${className}`}
      role={decorative ? undefined : "img"}
      aria-label={decorative ? undefined : "포투런"}
      aria-hidden={decorative || undefined}
    >
      {variant !== "wordmark" ? (
        <Image
          src={reverse ? symbolLime : symbol}
          alt=""
          className="brand-symbol"
          width={48}
          height={40}
          sizes="48px"
          priority={priority}
        />
      ) : null}
      {variant !== "symbol" ? (
        <Image
          src={reverse ? wordmarkReverse : wordmark}
          alt=""
          className="brand-wordmark"
          width={160}
          height={37}
          sizes="160px"
          priority={priority}
        />
      ) : null}
    </span>
  );
}
