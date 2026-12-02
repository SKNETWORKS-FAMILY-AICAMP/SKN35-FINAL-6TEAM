// 팀 화면에서 '기업 어드민'(frontend/admin.html, 시안 v17)을 여는 얇은 틀.
// iframe 으로 띄워 팀 화면의 스타일·라우팅과 서로 섞이지 않게 한다.
// demo 를 주면 어드민 로그인 없이 그 역할(관리자/상담원)로 바로 들어간다.
export function CompanyAdminFrame({ demo }: { demo: "ADMIN" | "AGENT" }) {
  return (
    <iframe
      title="기업 어드민"
      src={`/admin.html?demo=${demo}`}
      style={{ position: "fixed", inset: 0, width: "100%", height: "100%", border: 0 }}
    />
  );
}
