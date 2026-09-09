import Image from "next/image";
import Link from "next/link";
import logo from "../../public/brand/logo-color.webp";

type BrandLogoProps = { placement?: "header" | "footer" };

/** One accessible home link, with intrinsic image dimensions to prevent layout shift. */
export function BrandLogo({ placement = "header" }: BrandLogoProps) {
  return <Link href="/" className={`brand brand--${placement}`} aria-label="포투런 홈">
    <Image src={logo} alt="" className="brand-image" sizes={placement === "header" ? "(max-width: 767px) 148px, 176px" : "132px"} priority={placement === "header"} />
  </Link>;
}
