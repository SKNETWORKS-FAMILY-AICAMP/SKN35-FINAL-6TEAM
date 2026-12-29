// 5역할 설명표. 나중에 만들 가이드 메뉴에서 쓰려고 남겨 둔다(2026-12-23 사용자 결정). 지금은 어느 화면에도 없다.
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { AI_ROLES, WAY_LABEL } from "../aiRoles";
import { Chip } from "./v2";

export function AiRoleGuide({ go }: Pick<PageProps, "go">) {
  const [id, setId] = useState(AI_ROLES[1].id);
  const role = AI_ROLES.find((r) => r.id === id) ?? AI_ROLES[0];
  return (
    <div className="emgrid">
      <section className="box slbox">
        <div className="slhead">
          <h2>담당 목록</h2>
        </div>
        <div className="slscroll">
          <table className="sltable emtable">
            <thead>
              <tr>
                <th>담당</th>
                <th>하는 일</th>
                <th>방식</th>
                <th>구현</th>
              </tr>
            </thead>
            <tbody>
              {AI_ROLES.map((r) => (
                <tr key={r.id} className={r.id === id ? "sel" : ""}>
                  <td>
                    <button
                      type="button"
                      className="lnk"
                      aria-pressed={r.id === id}
                      onClick={() => setId(r.id)}
                    >
                      {r.name}
                    </button>
                  </td>
                  <td className="wrap">{r.job}</td>
                  <td>
                    <Chip tone={WAY_LABEL[r.way][1]}>{WAY_LABEL[r.way][0]}</Chip>
                  </td>
                  <td>
                    {r.code ? (
                      <Chip tone="green">코드 있음</Chip>
                    ) : (
                      <Chip tone="amber">설계만</Chip>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="box slbox">
        <div className="slhead">
          <h2>{role.name}</h2>
          {role.link && (
            <button type="button" className="act" onClick={() => go(role.link![1])}>
              {role.link[0]}
            </button>
          )}
        </div>
        <dl className="emdl">
          {[
            ["받는 것", role.input],
            ["내놓는 것", role.output],
            ["사람이 확인하는 곳", role.human],
            ["실패하면", role.fail],
          ].map(([k, v]) => (
            <div key={k} style={{ display: "contents" }}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        {role.memo && <p className="slsub">{role.memo}</p>}
      </section>
    </div>
  );
}
