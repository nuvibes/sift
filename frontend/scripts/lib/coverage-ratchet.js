/**
 * @typedef {{ untouched: number, lines: number, uncovered_lines: number }} Coverage
 * @typedef {{ regressed: string[], worse: string[], better: string[] }} Verdict
 */

/** @param {Coverage} recorded
 * @param {Coverage} measured
 * @returns {Verdict}
 */
export function compareCoverage(recorded, measured) {
	const shareFell = measured.lines < recorded.lines;
	const uncoveredRose = measured.uncovered_lines > recorded.uncovered_lines;

	const regressed = [];
	if (measured.untouched > recorded.untouched) regressed.push('untouched');
	if (shareFell && uncoveredRose) regressed.push('lines');

	// quirk: The coverage tool counts a line or two more on Windows or on Linux for the same tree
	const worse = [];
	const better = [];
	if (!regressed.includes('lines') && uncoveredRose) worse.push('uncovered_lines');
	if (measured.untouched < recorded.untouched) better.push('untouched');
	if (measured.uncovered_lines < recorded.uncovered_lines) better.push('uncovered_lines');
	return { regressed, worse, better };
}

/** @param {Record<string, { lines: { pct: number, total: number, covered: number } }>} summary
 * @returns {Coverage}
 */
export function measure(summary) {
	const files = Object.entries(summary).filter(([path]) => path !== 'total');
	return {
		untouched: files.filter(([, one]) => one.lines.pct === 0).length,
		lines: summary.total.lines.pct,
		uncovered_lines: summary.total.lines.total - summary.total.lines.covered
	};
}

/** @param {Coverage} recorded
 * @param {Coverage} measured
 * @param {Verdict} verdict
 * @returns {string}
 */
export function describeMove(recorded, measured, verdict) {
	/** @param {keyof Coverage} name */
	const was = (name) => `${name} ${measured[name]} (recorded ${recorded[name]})`;
	const lines = [
		...verdict.worse.map((name) => `    worse:  ${was(/** @type {keyof Coverage} */ (name))}`),
		...verdict.better.map((name) => `    better: ${was(/** @type {keyof Coverage} */ (name))}`)
	];
	if (verdict.worse.length > 0) {
		lines.push(
			'    Not a regression: the share of lines covered falls AND the count of uncovered lines',
			'    rises only when code arrives with thinner tests than the rest, and here only one moved.'
		);
	}
	return lines.join('\n');
}
