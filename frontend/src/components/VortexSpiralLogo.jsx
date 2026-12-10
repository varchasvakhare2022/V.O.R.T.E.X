import { motion } from "framer-motion";

const logoSrc = "./vortex-logo.svg";

export default function VortexSpiralLogo({
  size = 112,
  animated = false,
  className = "",
  glow = true,
  alt = "VORTEX logo",
}) {
  const image = (
    <img
      src={logoSrc}
      width={size}
      height={size}
      alt={alt}
      className={className}
      draggable="false"
      style={{
        width: size,
        height: size,
        objectFit: "contain",
        display: "block",
        filter: glow
          ? "drop-shadow(0 0 14px rgba(120, 255, 226, 0.45)) drop-shadow(0 0 28px rgba(79, 191, 169, 0.25))"
          : "none",
      }}
    />
  );

  if (!animated) {
    return image;
  }

  return (
    <motion.div
      animate={{
        rotate: [0, 360],
        scale: [0.98, 1.02, 0.98],
        opacity: [0.92, 1, 0.92],
      }}
      transition={{
        rotate: { duration: 18, repeat: Infinity, ease: "linear" },
        scale: { duration: 4.2, repeat: Infinity, ease: "easeInOut" },
        opacity: { duration: 2.8, repeat: Infinity, ease: "easeInOut" },
      }}
      style={{ width: size, height: size }}
      className={className}
    >
      <motion.div
        animate={{
          filter: [
            "drop-shadow(0 0 14px rgba(96,234,255,0.22)) drop-shadow(0 0 30px rgba(37,99,235,0.18))",
            "drop-shadow(0 0 24px rgba(96,234,255,0.42)) drop-shadow(0 0 54px rgba(37,99,235,0.28))",
            "drop-shadow(0 0 14px rgba(96,234,255,0.22)) drop-shadow(0 0 30px rgba(37,99,235,0.18))",
          ],
        }}
        transition={{ duration: 3.6, repeat: Infinity, ease: "easeInOut" }}
      >
        {image}
      </motion.div>
    </motion.div>
  );
}
