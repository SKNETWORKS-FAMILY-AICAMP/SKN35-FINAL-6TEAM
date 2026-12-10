// 팀 화면에서 '기업 어드민'(frontend/admin.html, 시안 v17)을 여는 얇은 틀.
// iframe 으로 띄워 팀 화면의 스타일·라우팅과 서로 섞이지 않게 한다.
// source=demo: 어드민 로그인 없이 그 역할로 바로 들어가 시연 더미 데이터를 본다.
// source=team: 팀 관리자 로그인 상태로 들어가 팀 TiDB 를 읽어 채운 데이터를 본다.
export function CompanyAdminFrame({
  domain,
  source,
  role,
}: {
  domain: "pc" | "interior";
  source: "demo" | "team";
  role: "ADMIN" | "AGENT";
}) {
  const query = source === "team" ? "mode=team" : `demo=${role}`;
  return (
    <iframe
      title="기업 어드민"
      src={`/admin.html?${query}&storefront=${domain}`}
      style={{ position: "fixed", inset: 0, width: "100%", height: "100%", border: 0 }}
    />
  );
}
