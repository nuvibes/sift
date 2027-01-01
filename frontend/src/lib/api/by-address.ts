import type { paths } from './schema';

export type Verb = 'get' | 'post' | 'put' | 'patch' | 'delete';

type WithoutPrefix<Path> = Path extends `/api${infer Rest}` ? Rest : never;

type WithValues<Path extends string> = Path extends `${infer Head}{${string}}${infer Tail}`
	? `${Head}${string}${WithValues<Tail>}`
	: Path;

type Written<Key> = WithValues<WithoutPrefix<Key>>;

type Having<V extends Verb> = {
	[Key in keyof paths]: paths[Key] extends Record<V, { responses: unknown }> ? Key : never;
}[keyof paths];

export type AddressOf<V extends Verb> = Written<Having<V>>;

type Same<Key, Path> = Key extends unknown
	? [Path] extends [Written<Key>]
		? [Written<Key>] extends [Path]
			? Key
			: never
		: never
	: never;

type Fitting<Key, Path> = Key extends unknown
	? [Path] extends [Written<Key>]
		? Key
		: never
	: never;

type Deep<Path> = Path extends `${string}/${infer Rest}` ? [0, ...Deep<Rest>] : [];

type AsDeep<Key, Path> = Key extends unknown
	? Deep<WithoutPrefix<Key>> extends Deep<Path>
		? Key
		: never
	: never;

type KeyOf<V extends Verb, Path> = [Same<Having<V>, Path>] extends [never]
	? AsDeep<Fitting<Having<V>, Path>, Path>
	: Same<Having<V>, Path>;

type Operation<V extends Verb, Path> =
	KeyOf<V, Path> extends infer Key extends keyof paths
		? paths[Key] extends Record<V, infer One>
			? One
			: never
		: never;

type Json<Response> = Response extends { content: { 'application/json': infer Body } }
	? Body
	: undefined;

type Good = 200 | 201 | 202 | 203 | 204;

type AnswerOf<One> = One extends { responses: infer Responses }
	? { [Code in keyof Responses & Good]: Json<Responses[Code]> }[keyof Responses & Good]
	: never;

export type Answer<V extends Verb, Path> = Path extends unknown
	? AnswerOf<Operation<V, Path>>
	: never;

type Taken<Value> = Value extends readonly (infer One)[]
	? readonly Taken<One>[]
	: Value extends object
		? { [Key in keyof Value]: Taken<Value[Key]> }
		: Value;

type Asked<Query> = {
	[Key in keyof Query]:
		| Taken<Query[Key]>
		| (NonNullable<Query[Key]> extends readonly (infer One)[] ? One : never)
		| (number extends Query[Key] ? string : never)
		| (boolean extends Query[Key] ? string : never);
};

type BodyOf<One> = One extends { requestBody: { content: { 'application/json': infer Body } } }
	? { body: Taken<Body> }
	: One extends { requestBody?: { content: { 'application/json': infer Body } } }
		? { body?: Taken<Body> }
		: One extends { requestBody: { content: { 'multipart/form-data': unknown } } }
			? { body: FormData }
			: { body?: undefined };

type QueryOf<One> = One extends { parameters: { query: infer Query } }
	? { query: Asked<Query> }
	: One extends { parameters: { query?: infer Query } }
		? { query?: Asked<NonNullable<Query>> }
		: { query?: undefined };

interface Always {
	signal?: AbortSignal;
	keepalive?: boolean;
}

export type Given<V extends Verb, Path> = Path extends unknown
	? Always & BodyOf<Operation<V, Path>> & QueryOf<Operation<V, Path>>
	: never;

export type Rest<V extends Verb, Path> =
	Record<never, never> extends Given<V, Path> ? [given?: Given<V, Path>] : [given: Given<V, Path>];
