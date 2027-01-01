import { type Arriving, transferTo } from './transfer';

export interface TransferRequest {
	id: string;
	url: string;
	headers: Record<string, string>;
	at: Arriving;
	total: number | null;
	zone?: string | null;
}

export type TransferMessage =
	| { id: string; kind: 'progress'; received: number; total: number | null }
	| { id: string; kind: 'settled'; path: string | null };

const port = process.parentPort;

port.on('message', (event) => {
	const job = event.data as TransferRequest;
	void run(job);
});

async function run(job: TransferRequest): Promise<void> {
	const say = (message: TransferMessage): void => port.postMessage(message);
	let path: string | null = null;
	try {
		path = await transferTo(
			(url, init) => fetch(url, init),
			job.url,
			job.headers,
			job.at,
			job.total,
			(received, total) => say({ id: job.id, kind: 'progress', received, total }),
			job.zone ?? null
		);
	} catch {}
	say({ id: job.id, kind: 'settled', path });
}
