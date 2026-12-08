// 프론트 소스의 확장자 없는 상대 import("./sentenceSplitter")를 .ts 로 찾게 합니다.
// Node 의 타입 지우기 실행은 확장자를 붙여 주지 않습니다. spoken.ts 가 register 로 씁니다.
export async function resolve(specifier, context, next) {
  try {
    return await next(specifier, context);
  } catch (error) {
    const relative = specifier.startsWith("./") || specifier.startsWith("../");
    if (relative && !/\.[cm]?[jt]s$/.test(specifier)) return next(`${specifier}.ts`, context);
    throw error;
  }
}
