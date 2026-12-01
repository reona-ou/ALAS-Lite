import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

function robocopySync(src, dst, extraArgs = []) {
  fs.mkdirSync(dst, { recursive: true });
  const res = spawnSync(
    'robocopy',
    [src, dst, '/E', '/NFL', '/NDL', '/NJH', '/NJS', '/NC', '/NS', '/NP', ...extraArgs],
    { stdio: 'inherit' }
  );
  if (res.status === null || res.status >= 8) {
    throw new Error(`robocopy failed (${res.status}) from ${src} to ${dst}`);
  }
}

function parseMode(argv) {
  const idx = argv.indexOf('--mode');
  const raw = idx >= 0 ? argv[idx + 1] : 'all';
  if (raw === 'full' || raw === 'overlay' || raw === 'all') {
    return raw;
  }
  throw new Error(`Unsupported --mode "${raw}". Use full, overlay, or all.`);
}

const mode = parseMode(process.argv.slice(2));
const root = process.cwd();
const refRoot = path.join(root, 'ref', 'AzurLaneAutoScript');
const distSrc = path.join(root, 'dist');
if (!fs.existsSync(distSrc)) {
  throw new Error('dist/ not found. Run npm run build first.');
}

fs.mkdirSync(path.join(root, 'release'), { recursive: true });
for (const legacyName of [
  'ALAS-Lite-Portable',
  'ALAS-Lite-Portable.zip',
  'ALAS-Lite-Standalone',
  'ALAS-Lite-Standalone.zip',
  'ALAS-Lite-Standalone-App',
  'ALAS-Lite-Full-App',
  'ALAS-Lite-Full-Desktop',
]) {
  const legacyPath = path.join(root, 'release', legacyName);
  if (fs.existsSync(legacyPath)) {
    fs.rmSync(legacyPath, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 });
  }
}

// Compile .NET 10 + WebView2 PerMonitorV2 self-contained shell once
const publishDir = path.join(root, 'tmp', 'shell_publish_stage', 'sc');
const csproj = path.join(root, 'desktop', 'AlasLiteShell', 'AlasLiteShell.csproj');
if (fs.existsSync(csproj)) {
  fs.rmSync(publishDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 150 });
  const env = {
    ...process.env,
    DOTNET_CLI_HOME: path.join(root, 'tmp', 'dotnet_home'),
    NUGET_PACKAGES: path.join(root, 'tmp', 'nuget_cache'),
    DOTNET_SKIP_FIRST_TIME_EXPERIENCE: '1',
  };
  execFileSync(
    'dotnet',
    [
      'publish',
      csproj,
      '-c',
      'Release',
      '-r',
      'win-x64',
      '--no-restore',
      '-p:SelfContained=true',
      '-p:PublishSingleFile=true',
      '-p:DebugType=none',
      '-p:DebugSymbols=false',
      '-p:IncludeNativeLibrariesForSelfExtract=true',
      '-p:EnableCompressionInSingleFile=true',
      '-o',
      publishDir,
    ],
    { stdio: 'inherit', env }
  );
}

const pkgJson = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
let localCommit = null;
let history = [];
try {
  const gitLog = execFileSync(
    'git',
    ['-C', refRoot, 'log', '-n', '15', '--pretty=format:%h---%an---%ad---%s', '--date=iso'],
    { encoding: 'utf8' }
  ).trim();
  history = gitLog
    .split('\n')
    .filter(Boolean)
    .map((line) => {
      const [sha1, author, time, ...msgParts] = line.split('---');
      return { sha1, author, time, message: msgParts.join('---') };
    });
  localCommit = history[0] || null;
} catch {
  // Ignore if ref/ is absent (e.g. CI minimal build)
}

function stageCommonAssets(stageDir, isFull) {
  fs.cpSync(distSrc, path.join(stageDir, 'dist'), { recursive: true });

  const backendDest = path.join(stageDir, 'backend');
  fs.mkdirSync(backendDest, { recursive: true });
  for (const file of [
    '__init__.py',
    'api_lite.py',
    'frontend_updater.py',
    'log_hub.py',
    'standalone_runtime.py',
    'launch_lite.py',
    'portable_setup.py',
    'requirements-lite.txt',
    'README.md',
  ]) {
    fs.copyFileSync(path.join(root, 'backend', file), path.join(backendDest, file));
  }

  const schemasDest = path.join(stageDir, 'schemas');
  const i18nDest = path.join(schemasDest, 'i18n');
  fs.mkdirSync(i18nDest, { recursive: true });
  fs.copyFileSync(path.join(refRoot, 'module/config/argument/menu.json'), path.join(schemasDest, 'menu.json'));
  fs.copyFileSync(path.join(refRoot, 'module/config/argument/args.json'), path.join(schemasDest, 'args.json'));
  fs.copyFileSync(path.join(refRoot, 'config/template.json'), path.join(schemasDest, 'template.json'));
  for (const lang of ['zh-CN.json', 'zh-TW.json', 'en-US.json', 'ja-JP.json']) {
    fs.copyFileSync(path.join(refRoot, 'module/config/i18n', lang), path.join(i18nDest, lang));
  }

  const repoField = pkgJson.repository;
  const frontendRepo = typeof repoField === 'string' ? repoField : repoField?.url || '';

  fs.writeFileSync(
    path.join(schemasDest, 'version.json'),
    JSON.stringify(
      {
        app_version: pkgJson.version || '0.1.0',
        frontend_repository: frontendRepo,
        branch: 'master',
        repository: 'https://github.com/LmeSzinc/AzurLaneAutoScript',
        local: localCommit,
        upstream: localCommit,
        history,
      },
      null,
      2
    ),
    'utf8'
  );

  if (fs.existsSync(publishDir)) {
    fs.cpSync(publishDir, stageDir, {
      recursive: true,
      filter: (src) => !src.endsWith('.xml') && !src.endsWith('.pdb'),
    });
  }

  fs.copyFileSync(path.join(root, 'AlasLiteWeb.bat'), path.join(stageDir, 'AlasLiteWeb.bat'));
  fs.writeFileSync(
    path.join(stageDir, 'README_PORTABLE.txt'),
    isFull
      ? [
          'ALAS Lite Full (内置完整 ALAS 核心 + Python 3.7.6 运行时 + .NET 10 原生桌面壳)',
          '====================================================================',
          '适用场景：换到新电脑 / 空白目录开箱即用，无需预先安装 Python、Git、.NET 或原版 ALAS。',
          '使用方式：',
          '  1. 解压到任意普通目录（不要直接在压缩包预览临时目录中运行）。',
          '  2. 双击 AlasLite.exe 启动桌面端（高分屏清晰缩放 + 深色标题栏）。',
          '  3. 首次启动会自动初始化 config/deploy.yaml 与 config/alas.json；可通过右上角导入旧版 JSON。',
          '  4. 如需浏览器模式可运行 AlasLiteWeb.bat。',
          '',
        ].join('\r\n')
      : [
          'ALAS Lite Overlay (轻量覆盖版 · .NET 10 WebView2 原生桌面壳 + 新前端)',
          '====================================================================',
          '适用场景：已有完整 AzurLaneAutoScript 目录的电脑（复用原版 toolkit\\python.exe 与核心代码）。',
          '使用方式：',
          '  1. 直接解压覆盖到已有 AzurLaneAutoScript 根目录（不会覆盖 config/、alas.py 或 toolkit/）。',
          '  2. 双击 AlasLite.exe 即可使用新前端启动真实 ALAS；原版 Alas.exe 不受影响。',
          '  3. 如需浏览器模式可运行 AlasLiteWeb.bat。',
          '',
        ].join('\r\n'),
    'utf8'
  );
}

function forceRemoveDir(targetPath) {
  if (!fs.existsSync(targetPath)) return;
  execFileSync(
    'powershell.exe',
    ['-NoProfile', '-Command', `if (Test-Path '${targetPath}') { Remove-Item -LiteralPath '${targetPath}' -Recurse -Force }`],
    { stdio: 'inherit' }
  );
}

function buildTarget(targetMode) {
  const isFull = targetMode === 'full';
  const pkgName = isFull ? 'ALAS-Lite-Full' : 'ALAS-Lite-Overlay';
  const stageDir = path.join(root, 'tmp', 'stage', pkgName);
  const outDir = path.join(root, 'release', pkgName);
  const zipPath = path.join(root, 'release', `${pkgName}.zip`);

  forceRemoveDir(stageDir);
  fs.rmSync(zipPath, { force: true, maxRetries: 5, retryDelay: 150 });
  fs.mkdirSync(stageDir, { recursive: true });

  stageCommonAssets(stageDir, isFull);

  if (isFull) {
    robocopySync(refRoot, stageDir, [
      '/XD',
      '.github',
      'tests',
      '__pycache__',
      'log',
      'screenshots',
      '/XF',
      'alas.json',
      'deploy.yaml',
    ]);
    const toolkitCache = path.join(root, 'tmp', 'cache', 'alas_toolkit');
    if (!fs.existsSync(path.join(toolkitCache, 'python.exe'))) {
      throw new Error('Missing cached ALAS toolkit in tmp/cache/alas_toolkit.');
    }
    robocopySync(toolkitCache, path.join(stageDir, 'toolkit'), ['/XD', 'WebApp', '__pycache__']);
  }

  execFileSync(
    'powershell.exe',
    [
      '-NoProfile',
      '-Command',
      `Add-Type -AssemblyName System.IO.Compression.FileSystem; [System.IO.Compression.ZipFile]::CreateFromDirectory('${stageDir}', '${zipPath}', [System.IO.Compression.CompressionLevel]::Optimal, $false)`,
    ],
    { stdio: 'inherit' }
  );

  robocopySync(stageDir, outDir, ['/MIR']);
  const zipStat = fs.statSync(zipPath);
  console.log(`PORTABLE_PACKAGE_OK dir=${outDir} zip=${zipPath} sizeMB=${(zipStat.size / (1024 * 1024)).toFixed(2)}`);
}

if (mode === 'all') {
  buildTarget('overlay');
  buildTarget('full');
} else {
  buildTarget(mode);
}
