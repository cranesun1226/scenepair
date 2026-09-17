import Image from "next/image";
import logo from "../../public/brand/logo-color.webp";

export function SurfaceBrand({ href }: { href: string }) {
  return <a className="surface-brand" href={href} aria-label="포투런 홈으로 이동">
    <Image src={logo} alt="" className="surface-brand-logo" priority sizes="128px" />
  </a>;
}
