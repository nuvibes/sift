// Whether the client's unit tests may run on the Node.js that is running them.
//
// `.nvmrc` pins the version the hosted checks use, and the browser globals Node.js itself supplies
// (Blob, File, fetch) differ between versions, so a test can pass here on another one and fail
// there. A run on another version is refused rather than believed.

/** The variable that runs the tests anyway when it is `1`. No SIFT_ prefix: Sift itself refuses to
 *  start on a SIFT_ variable it does not know, and shares this environment. */
export const ANYWAY = 'UNIT_ANY_NODE';

/** @param {string} version */
const bare = (version) => version.trim().replace(/^v/, '');

/**
 * What to do about `running` (`process.version`) where `.nvmrc` holds `pinned`: nothing, say
 * `warning` and carry on, or say `refusal` and stop.
 *
 * @param {{ running: string, pinned: string, env: Record<string, string | undefined> }} asked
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
