/* Running a verified installer with no window, for an update asked from another computer. */

import { spawn } from 'node:child_process';

/* The installer's own switches: no pages, wait for this copy to leave rather than stop it, and open
 * Sift again once it has finished. The install is per user, so Windows asks nothing either. */
export const SILENT_INSTALL_ARGS = ['--updated', '/S', '--force-run'] as const;

type Spawn = typeof spawn;

/** Start the installer on its own, outliving this process: '' once it is running, else why not. */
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
		child.once('error', (error) => settle(error.message || 'The installer did not start.'));
		child.once('spawn', () => {
			child.unref();
			settle('');
		});
	});
}
