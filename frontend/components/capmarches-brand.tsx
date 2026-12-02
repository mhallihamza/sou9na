import Image from "next/image";
import styles from "./capmarches-brand.module.css";

export function BrandMark({ size = 36, inverse = false }: { size?: number; inverse?: boolean }) {
  return <Image src="/capmarches-mark.png" alt="" width={size} height={size} unoptimized
    className={inverse ? `${styles.mark} ${styles.inverse}` : styles.mark}/>;
}

export function BrandLockup({ inverse = false }: { inverse?: boolean }) {
  return <span className={styles.lockup} data-inverse={inverse || undefined} dir="ltr">
    <BrandMark inverse={inverse}/><span>CapMarchés</span>
  </span>;
}
