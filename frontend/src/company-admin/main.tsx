import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AdminApp } from "./AdminApp";

// 어드민 전용 진입점: frontend/admin.html → 이 파일. 손님 화면(src/main.tsx)과 따로 뜬다.
const root = document.getElementById("root");
if (!root) throw new Error("#root 요소가 없습니다");

createRoot(root).render(
  <StrictMode>
    <AdminApp />
  </StrictMode>,
);
