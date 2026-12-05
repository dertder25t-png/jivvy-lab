# Strict TypeScript playbook

- Read the whole request first. Match requested export names, signatures, return shapes and error behavior exactly.
- Write code that compiles cleanly under `strict`: no implicit `any`, no unused or undeclared names, every code path returns the declared type.
- Give exported functions and class members explicit parameter and return types. Let inference handle obvious locals.
- Prefer `unknown` over `any`. Narrow with `typeof`, `instanceof`, `in`, `Array.isArray`, discriminant checks or small type guards.
- Avoid `as` casts and non-null assertions. Prove the type with a check instead.
- Treat indexed access and map lookups as possibly `undefined`. Handle that case before use.
- Distinguish missing from falsy: `0`, `""`, `false` and `NaN` are different from `null` and `undefined`. Use `??` and `?.` deliberately.
- Model variants as discriminated unions and make switches exhaustive with a `never` check.
- Constrain generics only as much as needed, and preserve the caller's types through the result.
- Do not mutate arguments. Copy before sorting, reversing or splicing; use `readonly` where it clarifies intent.
- Never hand out references to internal mutable state.
- Consider empty input, single elements, duplicates, boundaries, negative and non-integer numbers, and unexpected ordering.
- Throw `Error` instances (or subclasses) with useful messages. In `catch`, treat the value as `unknown`.
- Await or return every promise. Decide whether work is sequential or concurrent, and handle rejection. Do not use `async` callbacks where the caller ignores the promise.
- Use `import type` or `export type` for type-only re-exports.
- Prefer the simplest design that satisfies all stated behavior. Keep code concise, with clear names and few comments.
- Before finishing, trace one normal case and one edge case through the code.
