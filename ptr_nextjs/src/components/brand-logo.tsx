import Image from "next/image";
import Link from "next/link";
import logo from "../../public/brand/logo-color.webp";

type BrandLogoProps = { placement?: "header" | "footer"; href?: string };

/** 이미지 고유 크기를 유지하는 접근 가능한 홈 링크다. */
export function BrandLogo({ placement = "header", href = "/" }: BrandLogoProps) {
  return <Link href={href} className={`brand brand--${placement}`} aria-label="포투런 홈">
    <Image src={logo} alt="" className="brand-image" sizes={placement === "header" ? "(max-width: 767px) 148px, 176px" : "132px"} loading="eager" />
  </Link>;
}
