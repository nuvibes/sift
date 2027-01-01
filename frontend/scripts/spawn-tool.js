// quirk: Node refuses to spawn a .cmd file without a shell and sets error instead of throwing
import { spawnSync } from 'node:child_process';

const WINDOWS = process.platform === 'win32';

/** @param {string} tool  the command, without any extension: 'npx', 'npm'
 * @param {string[]} args
 * @param {import('node:child_process').SpawnSyncOptions} [options]
 */
export function spawnTool(tool, args, options = {}) {
	if (!WINDOWS) return spawnSync(tool, args, { encoding: 'utf8', ...options });

	// quirk: Node deprecates an args array beside shell: true, as it joins the arguments without escaping them
	const unsafe = args.find((one) => /[\s"'`$&|<>;]/.test(one));
	if (unsafe !== undefined) {
		throw new Error(
			`spawnTool: refusing to run ${tool} with the argument ${JSON.stringify(unsafe)}. ` +
				'On Windows this goes through a shell as one string, so an argument holding a space or ' +
				'a shell character would be re-split or interpreted. Pass literals only, or spawn the ' +
				"tool's own entry point with node directly."
		);
	}
	return spawnSync(`${tool}.cmd ${args.join(' ')}`, {
		encoding: 'utf8',
		shell: true,
		...options
	});
}
