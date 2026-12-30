// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Performance pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';
import { sayDuration } from '$lib/shell/duration';
import { sayWindow } from '$lib/shell/when';
import { CALCULATING } from '$lib/jobs/calculating';
import { counted, filesSaid } from '$lib/entity/entity-counts';

/* The two hand-drawn blocks' addresses, so a search result and a link can ring them the way a
   setting's row is rung. */
export const MEASURE_ANCHOR = 'performance.measure';
export const KEEPING_UP_ANCHOR = 'performance.keeping_up';
/* The benchmark's own row (its Run press), where a toast about the run Sift started by itself
   lands: the row is rung on arrival, and the results are drawn under it. */
export const MEASURE_ROW = 'performance.benchmark';
/* The Concurrency row, whose Edit opens the page of numbers for how much Sift does at the same time. */
export const CONCURRENCY_ANCHOR = 'performance.concurrency';
/* The heading over each drive and share the benchmark read. */
export const SHARES_ANCHOR = 'performance.drives';
/* The most a benchmark run takes, the server's `budget.WHOLE_SECONDS`: its bar's length. */
export const RUN_SECONDS = 600;

/* A sentence's first letter up: Activity's words start a sentence here. */
const capitalized = (words: string) => words.charAt(0).toUpperCase() + words.slice(1);

/* What each stage of a run after the encoding rounds does, by the server's name for the stage. */
const STAGES: Record<string, string> = {
	decoder: 'Timing how fast the computer running Sift decodes video and seeks into a file\u2026',
	storage: 'Reading a few large files from each drive and share\u2026',
	previews: 'Generating previews on your GPU\u2026',
	tuning: 'Finding the fastest way to run each installed model\u2026',
	models: 'Timing each installed model\u2026',
	together: 'Running everything at the same time\u2026'
};

export const COPY = {
	lede: 'See the hardware of the computer running Sift, and choose how many tasks Sift runs at the same time.',
	/* The Browse suggestion's switch, folded under the GPU block's download press. */
	suggesting: 'Suggest downloading the models',
	hardware: {
		thisDevice: 'This device',
		sifts: 'The PC running Sift',
		copy: 'Copy',
		copied: 'Copied',
		copyDetails: 'Copy these details',
		cpu: 'CPU',
		threads: 'Threads',
		memory: 'Memory',
		gpu: 'GPU',
		alsoInstalled: 'Also installed',
		unnamedGpu: "A GPU that doesn't report its model",
		usesThisOne: ' (Sift uses this one)',
		unnamedPresent: "Found, but the GPU doesn't report its model",
		noGpu: 'None Sift can use',
		driver: 'Driver',
		encoders: 'Video encoders',
		noEncoders: 'None: video is converted on the CPU',
		unknown: 'Unknown',
		elsewhere:
			"You're viewing a library on the computer running Sift, which does the work. This device only plays video and shows this window.",
		faces: 'Recognizing faces',
		smartSearch: 'Smart Search',
		converting: 'Converting video'
	},
	measure: {
		name: 'Benchmarking the computer running Sift',
		row: 'Benchmark the computer running Sift',
		help: 'Measure how fast the computer running Sift is, so Automatic uses the numbers that suit it.',
		lede: 'The benchmark finds how much Sift can do at the same time without falling behind, which Sift otherwise only estimates from your CPU. The benchmark encodes the same short clip one at a time, then several at the same time. Next, the benchmark times how fast the computer decodes video and seeks into a file, how fast your GPU generates previews, and each installed model. Last, the benchmark reads a few large files and opens photos on each drive and network share your library is on. Each step has a fixed part of the time and ends with an answer and how sure the answer is.',
		/* How long, from the server's figure: this device's last run where it has one, else the limit. */
		about: (seconds = 0, timed = false): string =>
			seconds ? `${COPY.measure.lede} ${COPY.measure.takes(seconds, timed)}` : COPY.measure.lede,
		takes: (seconds: number, timed: boolean) =>
			timed
				? `The last benchmark took ${sayDuration(seconds) ?? 'a moment'}, and a benchmark never takes more than 10 minutes. The computer running Sift is busy while the benchmark runs.`
				: 'The benchmark takes up to 10 minutes and keeps the computer running Sift busy while it runs.',
		/* Whole minutes counted down from this device's last full run, or from the most a first one
		   can take; the last one in Activity's words, and Activity's Calculating before a figure. */
		left: (seconds?: number | null, most = false): string => {
			if (seconds === null || seconds === undefined) return `Time left: ${CALCULATING}`;
			if (seconds < 60) return `${capitalized(sayWindow(seconds, seconds))} left.`;
			const minutes = Math.ceil(seconds / 60);
			const said = `${counted(minutes)} ${minutes === 1 ? 'minute' : 'minutes'} left.`;
			return most ? `Up to ${said}` : said;
		},
		/* Before a run: what the person can do for a truer result. */
		quiet:
			'Close heavy programs such as games and video editors first, because the benchmark measures what the computer running Sift can do while it runs.',
		cancel: 'Cancel',
		/* After a Cancel, what the runner kept: what it finished, only where a result is on file. */
		canceled: (measured: boolean) =>
			measured
				? 'Benchmark canceled. The steps that finished are kept, and a benchmark you run within two days continues from there.'
				: 'Benchmark canceled. Nothing was kept, so the next run starts from the beginning.',
		cannotCancel: "Couldn't cancel the benchmark.",
		/* The first folder's wait: Skip imports it now on the usual settings. */
		skip: 'Skip',
		skipHelp:
			'Skip the benchmark to import your folder now with the usual settings. You can run the benchmark later from Settings > Performance.',
		busy: 'Benchmarking\u2026 the computer running Sift is busy until the benchmark finishes.',
		round: (at: number, of: number) =>
			`Round ${at} of up to ${of}. Each round encodes more clips at the same time than the last, then a final round tries a number between the two quickest. The rounds end early if the computer running Sift stops keeping up.`,
		roundsDone: (done: number, of: number, more: boolean) =>
			`Encoding rounds done: ${done} of up to ${of}.${more ? ' One more round tries a number between the two quickest.' : ''}`,
		stage: (step: string): string | undefined => STAGES[step],
		run: 'Run the benchmark',
		again: 'Run the benchmark again',
		unmeasured:
			"Sift runs the benchmark when you add your first folder. Until the benchmark has run, Generate and Identify read files on a network share in a slower way. The quicker way needs the benchmark's results.",
		/* Over the rows a run got only in part, which Automatic leaves out. */
		unsure: (n: number) =>
			`Sift isn't sure of ${n === 1 ? 'this number' : 'these numbers'}, so Automatic keeps ${n === 1 ? 'the one' : 'the ones'} it used before.`,
		wholeToCome: (byItself: boolean) =>
			`This is a first measure, taken so Sift could start importing your first folder's files. ${byItself ? "The full benchmark runs by itself once Sift has nothing else to do and nobody's using the computer running Sift. To run the full benchmark now, press Run the benchmark again." : "The full benchmark hasn't run yet. To run the full benchmark, press Run the benchmark again."}`,
		/* The two presses on the toasts about that run: the row while it runs or after a
		   failure, the row and its results once it set something. */
		open: 'Open',
		review: 'Review',
		failed: (why: string) =>
			`The benchmark didn't finish: ${why}. Sift keeps the numbers it was using.`,
		automatic: 'automatic',
		applying: 'Saving\u2026',
		apply: (n: number) => (n === 1 ? 'Use the measured number' : `Use the ${n} measured numbers`),
		yours: (n: number) =>
			n === 1
				? 'You set this number yourself, so Sift keeps it until you choose Automatic.'
				: 'You set these numbers yourself, so Sift keeps them until you choose Automatic.',
		agrees: 'Sift already uses the numbers the benchmark measured.',
		/* Beside the numbers a person set: the rest, listed under the fold. */
		matched: (n: number) =>
			n === 1
				? 'Sift already uses the other number the benchmark measured.'
				: `Sift already uses the other ${counted(n)} numbers the benchmark measured.`,
		/* The one reading taken while other programs were busy, in the server's own sentence; several
		   are counted, each under the fold. */
		disturbed: (warnings: string[]) =>
			warnings.length === 1
				? `${warnings[0]} That reading may be off.`
				: `${counted(warnings.length)} readings may be off because other programs were busy. To see which, open What the benchmark measured.`,
		matches: 'Numbers Sift uses',
		notEnough: 'The benchmark finished without enough results. Run the benchmark again.',
		stands: (day: string) =>
			`The last benchmark didn't get enough usable readings, so Sift kept the result from ${day}. For a new result, close other programs and run the benchmark again.`,
		decode: (fps: number, ms: number, share: boolean) =>
			`Decodes about ${counted(fps)} frames a second at 720p, and one seek into a file costs about ${ms} ms.${share ? " On a network share, Generate and Identify weigh both figures against the share's speed to choose how to read each file." : ''}`,
		/* A suggestion's one line; the server's whole reason is under More about this. */
		measuredHere: 'Measured on the computer running Sift.',
		/* Everything else a run found, folded under Apply. */
		found: 'What the benchmark measured',
		shares: 'Your drives and shares',
		sharesKeywords: 'drive drives disk nas network share shares speed read mb/s folders',
		/* The speeds below are seeks, not a copy: a share reads far slower this way. */
		seekSpeeds:
			'These speeds come from reads that jump around inside files, the way video is read, so copying a file is much faster.',
		shareReads: (n: number) =>
			`${n === 1 ? 'Sift opens 1 file at a time from every share' : `Sift uses ${counted(n)} simultaneous reads on every share`}. In each share's Details, the line in bold is where the share stopped getting faster. On a share, reading is the slow part. Sift imports files at the pace the share can serve, however busy the rest of the computer running Sift is.`,
		notMeasured: (why: string) => `Not measured: ${why}.`,
		unmeasuredShort: 'Not measured',
		folderCount: (n: number) => `${counted(n)} library ${n === 1 ? 'folder' : 'folders'}`,
		/* Tenths below 100 MB/s, whole and grouped above: nobody compares drives to a decimal. */
		rate: (mbps: number) => `${counted(mbps >= 100 ? Math.round(mbps) : mbps)} MB/s`,
		upTo: (mbps: number) => `Up to ${COPY.measure.rate(mbps)}`,
		readsAt: (n: number) =>
			n === 1 ? 'Reads 1 file at a time' : `Sift uses ${n} simultaneous reads`,
		quickestAt: (n: number) =>
			n === 1 ? 'Quickest reading 1 file at a time' : `Quickest at ${n} simultaneous reads`,
		widerReads:
			'Sift uses more simultaneous reads than the line in bold. Most of its reads are small, and more at the same time cost no speed here.',
		/* A step of a drive's ladder. */
		reads: (n: number) => (n === 1 ? '1 read' : `${n} simultaneous reads`),
		details: 'Details',
		level: (n: number) => `${n} at the same time`,
		photos: 'Photos opened per second',
		photosRate: (each: number, mbps: number) => `${counted(each)} (${COPY.measure.rate(mbps)})`,
		listed: 'Files and folders listed per second',
		achieved: "Sift's own reads, last ten minutes",
		achievedRate: (mbps: number, percent: number | null | undefined) =>
			`${COPY.measure.rate(mbps)}${percent === null || percent === undefined ? '' : `, ${percent}% of the top speed`}`,
		readSince: 'Read since Sift started',
		notReadYet: 'Nothing yet',
		perShare: 'Files read per share',
		folders: 'Library folders',
		gpu: 'Previews on your GPU',
		previews: (each: number) => `${each.toFixed(2)} previews a second`,
		models: 'Installed models',
		modelOn: (name: string, device: string) => `${name} on the ${device === 'cpu' ? 'CPU' : 'GPU'}`,
		files: (each: number) => `${each.toFixed(2)} files a second`,
		/* A level whose files failed, some or all; its rate where it was timed before they did. */
		levelFailed: (failed: number, atOnce: number, each: number) =>
			`${each > 0 ? `${COPY.measure.files(each)}, then` : `${COPY.measure.unmeasuredShort}:`} ${failed < atOnce ? `${counted(failed)} of ${filesSaid(atOnce)}` : filesSaid(failed)} failed`,
		perFile: (seconds: number, memory?: number | null, gpu?: number | null) =>
			`One task takes about ${seconds.toFixed(1)} seconds for each file.${memory ? ` One task takes up to ${counted(memory)} MB of memory.` : ` The memory one task takes wasn't measured.`}${gpu ? ` Loading the model took ${counted(gpu)} MB on the GPU.` : ''}`,
		cannotStart: "Couldn't start the benchmark.",
		stopped: 'The benchmark stopped responding.',
		cannotSave: "Couldn't save those numbers."
	},
	pause: {
		tiny: 'under a tenth of a second',
		seconds: (s: string) => `${s} seconds`
	},
	/* ONE BLOCK, ONE QUESTION. A person asking "is Sift slow" should not have to read four
	   tables to find out. */
	keepingUp: {
		name: 'Is Sift keeping up?',
		searchHelp:
			"See whether Sift stopped responding or had to wait since it started, and whether it's waiting now.",
		yes: 'Yes. Sift has answered straight away since it started.',
		times: (n: number) => `${n.toLocaleString()} ${n === 1 ? 'time' : 'times'}`,
		measuring: (times: string) =>
			`Sift fell behind ${times} during the benchmark, which is how the benchmark measures, so those waits aren't counted.`,
		/* The worst of the four since Sift started, in the words of the thing that was slow. */
		was: {
			loop: (times: string, pause: string) =>
				`Not always. Since it started, Sift stopped responding ${times}, and the longest pause was ${pause}.`,
			threads: (times: string, pause: string) =>
				`Not always. Since Sift started, video and file work waited for a free worker ${times}, and the longest wait was ${pause}.`,
			database: (times: string, pause: string) =>
				`Not always. Since Sift started, screens waited for the database ${times}, and the longest wait was ${pause}.`,
			queue: (times: string, pause: string) =>
				`Not always. Since Sift started, it fell behind with its work ${times}, and the longest it was behind was ${pause}.`
		},
		/* Happening at this moment, which outranks anything in the past. */
		now: {
			threads: (pause: string) =>
				`Not right now. Video and file work has been waiting ${pause} for a free worker, so video may stutter.`,
			database: (pause: string) =>
				`Not right now. Screens have been waiting ${pause} for the database, so every screen is slow.`,
			queue: (pause: string) =>
				`Not right now. Sift is ${pause} behind with its work, so screens are slow to load.`
		},
		/* What doing less at the same time would change, said once, under the verdict. */
		busyHelp:
			'Something heavy is running, such as a scan or face recognition. To free the computer running Sift, lower the numbers under Concurrency.',
		details: 'The readings behind this answer',
		what: 'What',
		longest: 'Longest',
		timesHeading: 'Times',
		rightNow: 'Right now',
		clear: 'clear',
		loop: 'Sift itself',
		threads: 'Video and file work',
		database: 'Screens reading the database',
		queue: 'Work waiting for Sift',
		explain:
			'Sift itself is the longest time the whole app stopped responding. Video and file work is how long a task waited for a free worker. Screens reading the database is how long a screen waited for a free database connection. Work waiting for Sift is how long Sift took to get through the work already waiting for it. Times counts each wait of a quarter of a second or more since Sift started.',
		sweeping: (what: string) =>
			`Sift is reading the whole library right now: ${what}. The reading uses one database connection of its own and ends by itself.`,
		slowLookups: (microseconds: string) =>
			`When Sift started, one database lookup on the computer running Sift took ${microseconds} microseconds, which is what a database on a network drive costs. Moving the data folder to a local disk will help.`,
		connections: (n: number) =>
			`Screens share ${n} database ${n === 1 ? 'connection' : 'connections'}, set by Tasks at the same time under Concurrency.`,
		/* Programs Sift starts that ran with Sift's own rights instead of their protection. */
		unprotected: {
			lead: (times: string) =>
				`Since Sift started, some programs it runs had Sift's full permissions instead of limited ones: ${times}.`,
			/* Each reason in plain words; any other is a program, by its own name. */
			share: 'A file on a network share, which is expected when the library lives on one',
			refused: 'Windows refused the limited permissions',
			program: (name: string) => `${name} can't start with limited permissions`,
			reason: (why: string, times: string) => `${why}: ${times}`
		}
	},
	/* How much Sift does at the same time: one row on the pane, and a page of its own behind its Edit. */
	much: {
		name: 'Concurrency',
		help: 'Choose how much Sift does at the same time, so imports run faster or the computer running Sift stays quick.',
		edit: 'Edit',
		editLabel: 'Edit concurrency',
		atOnce: 'Background work',
		faces: 'Recognizing faces',
		facesHelp:
			'Choose how much of the computer running Sift face recognition uses, while Smart Search shares the tasks above.',
		/* Over the numbers on Concurrency's page, each Automatic or Manual. */
		ceilings:
			'Automatic keeps each number at what suits the computer running Sift, and Manual keeps the number you choose.',
		automatic: 'Automatic',
		automaticNote: 'Uses the share the benchmark measured',
		recognitionWhy: 'Choose Share to set this number yourself.'
	},
	/* The two tables whose only use is diagnosis, behind the same fold, with a Copy button: they
	   are what somebody pastes into a bug report, not what anybody reads to decide anything. */
	report: {
		name: 'For a bug report',
		lede: 'See what Sift spent its time on since it started, and copy the figures into a bug report.',
		copy: 'Copy',
		copied: 'Copied',
		copyLabel: 'Copy the figures for a bug report',
		work: 'Work',
		times: 'Times',
		total: 'Total',
		slowest: 'Slowest',
		read: 'Read',
		most: 'Most rows in one read'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.measure.name,
		section: 'performance',
		key: MEASURE_ANCHOR,
		help: COPY.measure.help,
		keywords:
			'self-test self test benchmark measure measuring tune speed cpu encode decode network share'
	},
	{
		name: COPY.keepingUp.name,
		section: 'performance',
		key: KEEPING_UP_ANCHOR,
		help: COPY.keepingUp.searchHelp,
		keywords: 'slow stutter freeze pause health responsive lag queue database workers keeping up'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.hardware.thisDevice,
		section: 'performance',
		keywords: 'this device hardware cpu memory ram computer'
	},
	{
		name: COPY.measure.row,
		key: MEASURE_ROW,
		section: 'performance',
		keywords: 'benchmark measure speed test this device disk'
	},
	{
		name: COPY.measure.shares,
		key: SHARES_ANCHOR,
		section: 'performance',
		keywords: COPY.measure.sharesKeywords
	},
	{
		name: COPY.measure.gpu,
		section: 'performance',
		keywords: 'gpu graphics card nvenc encoder previews benchmark'
	},
	{
		name: COPY.measure.matches,
		section: 'performance',
		keywords: 'benchmark numbers measured already used automatic settings'
	},
	{
		name: COPY.suggesting,
		key: 'performance.suggesting',
		section: 'performance',
		keywords: 'suggest download models browse new install not now'
	},
	{
		name: COPY.measure.models,
		section: 'performance',
		keywords: 'models faces smart search watermarks recognition benchmark memory'
	},
	{
		name: COPY.much.name,
		key: CONCURRENCY_ANCHOR,
		section: 'performance',
		help: COPY.much.help,
		keywords:
			'concurrency how much at the same time tasks workers previews scans network share reads faces budget share threads gentler faster automatic manual ceiling limit'
	},
	{
		name: COPY.much.atOnce,
		section: 'performance',
		keywords: 'background work at the same time workers threads cpu'
	},
	{
		name: COPY.much.faces,
		section: 'performance',
		keywords: 'recognizing faces at the same time workers speed'
	}
];
