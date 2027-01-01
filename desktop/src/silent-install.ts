import { spawn } from 'node:child_process';

export const SILENT_INSTALL_ARGS = ['--updated', '/S', '--force-run'] as const;

type Spawn = typeof spawn;

export function startSilently(installer: string, start: Spawn = spawn): Promise<string> {
	return new Promise((settle) => {
		let child: ReturnType<Spawn>;
		try {
			child = start(installer, [...SILENT_INSTALL_ARGS], {
				detached: true,
				stdio: 'ignore',
				windowsHide: true
			});
		} catch (error) {
			settle(error instanceof Error ? error.message : String(error));
			return;
		}
		child.once('error', (error) => settle(error.message || "The installer didn't start."));
		child.once('spawn', () => {
			child.unref();
			settle('');
		});
	});
}
