import { profileIcons } from "../lib/profileIconData";

interface ProfileIconProps {
  icon?: string | null;
  size?: number;
  className?: string;
}

export function ProfileIcon({ icon, size = 18, className = "" }: ProfileIconProps) {
  const key = icon === "robot" ? "user-robot" : icon || "user";
  const spec = profileIcons[key] || profileIcons.user;
  if (!spec) {
    return (
      <svg
        width={size}
        height={size}
        viewBox="0 0 448 512"
        className={className}
        aria-hidden="true"
      >
        <path
          fill="currentColor"
          d="M224 248a120 120 0 1 0 0-240 120 120 0 1 0 0 240zm-29.7 56C95.8 304 16 383.8 16 482.3 16 498.7 29.3 512 45.7 512l356.6 0c16.4 0 29.7-13.3 29.7-29.7 0-98.5-79.8-178.3-178.3-178.3l-59.4 0z"
        />
      </svg>
    );
  }
  return (
    <svg
      width={size}
      height={size}
      viewBox={spec.viewBox}
      className={className}
      aria-hidden="true"
    >
      {spec.paths.map((d, idx) => (
        <path key={idx} fill="currentColor" d={d} />
      ))}
    </svg>
  );
}
