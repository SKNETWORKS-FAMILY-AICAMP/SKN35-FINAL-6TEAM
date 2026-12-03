import type { Role } from "./types";

const PATHS: Record<Role, string> = {
  bed: "M5 29V11M5 23h30v6M35 23v-4a4 4 0 0 0-4-4H17v8M8 18.5a3 3 0 1 0 6 0 3 3 0 1 0-6 0",
  desk: "M4 14h32M7 14v16M33 14v16M22 14v8h11M25.500 18h4",
  chair: "M13 6v16h14M13 22l-2 11M27 22l2 11M13 22v0M27 22V12M13 12h14M13 6h14v6",
  wardrobe: "M9 5h22v28H9ZM20 5v28M17 18v4M23 18v4M12 33v2M28 33v2",
  sofa: "M9 18v-5a4 4 0 0 1 4-4h14a4 4 0 0 1 4 4v5M5 20a3 3 0 0 1 6 0v4h18v-4a3 3 0 0 1 6 0v9H5ZM8 29v3M32 29v3M20 9v15",
  table: "M4 15h32l-3 4H7ZM10 19l-2 13M30 19l2 13",
};

/** 사진이 없거나 뜨지 않을 때도 같은 그림을 쓴다 */
export function RoleIcon({ role }: { role: Role }) {
  return (
    <svg className="ic-role-icon" viewBox="0 0 40 40" aria-hidden="true">
      <path d={PATHS[role]} />
    </svg>
  );
}
