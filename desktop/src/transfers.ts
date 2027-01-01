import { utilityProcess } from 'electron';
import * as path from 'node:path';

import { type Arriving, markFailed, type Progress } from './transfer';
import type { TransferMessage, TransferRequest } from './transfer-worker';

export interface Child {
	postMessage(message: TransferRequest): void;
	on(event: 'message', listener: (message: TransferMessage) => void): void;
	on(event: 'exit', listener: () => void): void;
}

export type Fork = () => Child;

const forkWorker: Fork = () => {
	const child = utilityProcess.fork(path.join(__dirname, 'transfer-worker.js'), [], {
		serviceName: 'sift-transfer'
	});
	return child as unknown as Child;
};

interface Waiting {
	at: Arriving;
	onProgress: Progress;
	settle: (path: string | null) => void;
}

export class TransferPool {
	private child: Child | null = null;
	private readonly waiting = new Map<string, Waiting>();
	private next = 0;

	constructor(private readonly fork: Fork = forkWorker) {}

	start(
		url: string,
		headers: Record<string, string>,
		at: Arriving,
		total: number | null,
		onProgress: Progress,
		zone: string | null = null
	): Promise<string | null> {
		const id = String(++this.next);
		return new Promise((settle) => {
			this.waiting.set(id, { at, onProgress, settle });
			try {
				this.running().postMessage({ id, url, headers, at, total, zone });
			} catch {
				this.finish(id, null, true);
			}
		});
	}

	private running(): Child {
		if (this.child !== null) return this.child;
		const child = this.fork();
		this.child = child;
		child.on('message', (message: TransferMessage) => this.heard(message));
		child.on('exit', () => {
			this.child = null;
			for (const id of [...this.waiting.keys()]) this.finish(id, null, true);
		});
		return child;
	}

	private heard(message: TransferMessage): void {
		const job = this.waiting.get(message.id);
		if (job === undefined) return;
		if (message.kind === 'progress') {
			job.onProgress(message.received, message.total);
			return;
		}
		this.finish(message.id, message.path, false);
	}

	private finish(id: string, result: string | null, died: boolean): void {
		const job = this.waiting.get(id);
		if (job === undefined) return;
		this.waiting.delete(id);
		if (died) markFailed(job.at);
		job.settle(result);
	}
}

let pool: TransferPool | null = null;

export function transfers(): TransferPool {
	if (pool === null) pool = new TransferPool();
	return pool;
}
