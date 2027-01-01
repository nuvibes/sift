export const ANYWAY = 'UNIT_ANY_NODE';

/** @param {string} version */
const bare = (version) => version.trim().replace(/^v/, '');

/** @param {{ running: string, pinned: string, env: Record<string, string | undefined> }} asked
 * @returns {{ refusal?: string, warning?: string }}
 */
export function nodeVerdict({ running, pinned, env }) {
	const [here, wanted] = [bare(running), bare(pinned)];
	if (here === wanted) return {};
	const differs = `This is Node.js ${here}, and Sift's client tests are pinned to ${wanted} (.nvmrc).`;
	if (env[ANYWAY] === '1') {
		return { warning: `${differs} Running anyway, because ${ANYWAY} is 1.` };
	}
	return {
		refusal:
			`${differs}\n` +
			`  Switch to it and run the tests again: "nvm install ${wanted}" and "nvm use ${wanted}",\n` +
			`  or install ${wanted} from https://nodejs.org/download/release/v${wanted}/.\n` +
			`  To run on this version anyway, set ${ANYWAY}=1. A result from it can differ from the\n` +
			`  hosted run's.`
	};
}
