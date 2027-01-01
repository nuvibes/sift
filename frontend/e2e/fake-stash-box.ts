import { createServer, type IncomingMessage, type Server, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';

export interface FakePerformer {
	id: string;
	name: string;
	hair_color?: string;
	country?: string;
}

export interface FakeStashBoxes {
	route: string;
	endpointOf(host: string): string;
	asked: { host: string; query: string; variables: Record<string, unknown> }[];
	close(): Promise<void>;
}

function performer(one: FakePerformer): Record<string, unknown> {
	return {
		id: one.id,
		name: one.name,
		disambiguation: null,
		aliases: [],
		gender: null,
		birth_date: null,
		country: one.country ?? null,
		ethnicity: null,
		eye_color: null,
		hair_color: one.hair_color ?? null,
		height: null,
		cup_size: null,
		band_size: null,
		waist_size: null,
		hip_size: null,
		breast_type: null,
		career_start_year: null,
		career_end_year: null,
		tattoos: [],
		piercings: [],
		images: [],
		urls: [],
		scene_count: 0,
		studios: [],
		created: null,
		updated: null,
		merged_into_id: null
	};
}

function read(request: IncomingMessage): Promise<string> {
	return new Promise((resolve, reject) => {
		const parts: Buffer[] = [];
		request.on('data', (part: Buffer) => parts.push(part));
		request.on('end', () => resolve(Buffer.concat(parts).toString('utf8')));
		request.on('error', reject);
	});
}

function answer(response: ServerResponse, body: unknown): void {
	response.writeHead(200, { 'Content-Type': 'application/json' });
	response.end(JSON.stringify(body));
}

export async function startFakeStashBoxes(
	boxes: Record<string, FakePerformer[]>
): Promise<FakeStashBoxes> {
	const asked: FakeStashBoxes['asked'] = [];
	const server: Server = createServer((request, response) => {
		void (async () => {
			const host = new URL(request.url ?? '/', `http://${request.headers.host ?? 'unknown'}`)
				.hostname;
			const box = host.endsWith('.invalid') ? host.slice(0, -'.invalid'.length) : host;
			let sent: { query?: string; variables?: Record<string, unknown> } = {};
			try {
				sent = JSON.parse(await read(request));
			} catch {
				response.writeHead(400);
				response.end();
				return;
			}
			const query = String(sent.query ?? '');
			const variables = sent.variables ?? {};
			asked.push({ host: box, query, variables });
			const held = boxes[box];
			if (held === undefined) {
				response.writeHead(404);
				response.end();
				return;
			}
			if (query.includes('findPerformer(')) {
				const found = held.find((one) => one.id === variables.id);
				answer(response, { data: { findPerformer: found ? performer(found) : null } });
				return;
			}
			answer(response, { errors: [{ message: 'this stand-in only answers findPerformer' }] });
		})();
	});
	await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
	const { port } = server.address() as AddressInfo;
	return {
		route: `http://127.0.0.1:${port}`,
		endpointOf: (host: string) => `http://${host}.invalid/graphql`,
		asked,
		close: () => new Promise<void>((resolve) => server.close(() => resolve()))
	};
}
