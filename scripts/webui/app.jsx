// 财付通交易流水处理工具 — React 前端（版本号见 scripts/version.py）

const { useState, useEffect, useRef, useCallback } = React;

// ========== API 封装 ==========
// 动态检测：pywebview 6.x 的 bridge 是异步注入的，不能在模块顶层缓存

function getApi() {
    return window.pywebview?.api;
}

async function callApi(method, ...args) {
    const api = getApi();
    if (!api) {
        // 浏览器开发模式 fallback
        console.warn("pywebview API 不可用，使用模拟数据");
        return mockApi(method, ...args);
    }
    return api[method](...args);
}

// 开发模式的模拟 API（在浏览器中调试用）
function mockApi(method, ...args) {
    switch(method) {
        case 'select_folder': return prompt("模拟选择文件夹", "C:/data/source") || "";
        case 'select_file': return prompt("模拟选择文件", "C:/data/batch.xlsx") || "";
        case 'select_files': return prompt("模拟多选文件（|分隔）", "file1.xlsx|file2.xlsx") || "";
        case 'get_file_info': return { rows: 0, cols: 0, filename: args[0]?.split('/').pop() || "" };
        case 'start_batch_process': return "started";
        case 'start_merge_process': return "started";
        case 'get_batch_status': return {
            status: "idle", total: 0, current: 0, success: 0, fail: 0, skipped: 0, logs: [], result: {}
        };
        case 'get_version': return "4.7";
        case 'get_author': return "";
        case 'get_special_filter_config': return {
            "启用特殊日期": true,
            "特殊日期": ["02-14", "05-20"],
            "启用特殊金额": true,
            "金额模式": ["66.66", "88.88", "520", "1314"],
            "启用特殊备注": true,
            "备注关键词": ["快乐", "爱你", "恭喜", "谢谢", "桑拿", "足浴", "休闲", "会所", "按摩", "养生", "足疗", "SPA", "spa", "温泉", "酒店"],
            "启用特殊对手方": true,
            "对手侧账户名称关键词": ["桑拿", "足浴", "休闲", "会所", "按摩", "养生", "足疗", "SPA", "spa", "温泉", "酒店"],
        };
        case 'save_special_filter_config': return "ok";
        case 'get_mahjong_config': return {
            "商户排除关键词": ["公司", "店", "超市", "酒店", "科技"],
            "单晚最少对手方数": 2,
            "单晚最多对手方数": 10,
            "圈子最少对手方数": 2,
            "最少出现天数": 2,
            "分析开始时间": "20:00",
            "分析结束时间": "02:00",
            "备注1匹配": ["微信红包", "微信转账"],
            "交易用途类型匹配": ["转账"],
        };
        case 'save_mahjong_config': return "ok";
        default: return null;
    }
}

// ========== 工具函数 ==========

async function copyLogsToClipboard(logs) {
    const text = logs.join("\n");
    try {
        await navigator.clipboard.writeText(text);
    } catch {
        // fallback: 创建临时 textarea
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.left = "-9999px";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
    }
}

/** 将 HH:MM 字符串转为分钟数，失败返回 -1。自动归一化中英文冒号 */
function parseTime(timeStr) {
    if (!timeStr || typeof timeStr !== "string") return -1;
    // 归一化冒号：全角（中文输入法）→ 半角
    const cleaned = timeStr.trim().replace(/：/g, ":");
    const parts = cleaned.split(":");
    if (parts.length < 2) return -1;
    const h = parseInt(parts[0], 10);
    const m = parseInt(parts[1], 10);
    if (isNaN(h) || isNaN(m)) return -1;
    return h * 60 + m;
}

// ========== 组件 ==========

// --- 重新提取地点子组件 ---
function ReExtractPanel({ apiKey }) {
    const [reFile, setReFile] = useState("");
    const [reRunning, setReRunning] = useState(false);
    const [reResult, setReResult] = useState(null);  // {status, total, before, after, newly, logs, message}

    const handleSelectFile = async () => {
        const path = await callApi('select_file');
        if (path) setReFile(path);
    };

    const handleReExtract = async () => {
        if (!reFile || !apiKey) return;
        setReRunning(true);
        setReResult(null);
        try {
            const raw = await callApi('re_extract_locations', reFile, apiKey);
            const result = typeof raw === 'string' ? JSON.parse(raw) : raw;
            setReResult(result);
        } catch (e) {
            setReResult({ status: "error", message: e.message || String(e) });
        }
        setReRunning(false);
    };

    const canRun = reFile && apiKey && !reRunning;

    return (
        <div>
            <div className="form-row">
                <span className="form-label">目标 Excel 文件</span>
                <input
                    className="form-input"
                    value={reFile ? reFile.split('\\').pop().split('/').pop() : ''}
                    readOnly
                    placeholder="选择已有的输出 Excel..."
                    style={{fontSize: 12}}
                />
                <button className="btn btn-secondary" onClick={handleSelectFile} disabled={reRunning}>
                    选择
                </button>
            </div>
            <div style={{display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 8}}>
                <span style={{fontSize: 11, color: "var(--text-secondary)"}}>
                    ⚡ 仅更新「地点」列，已有非"无"值不覆盖
                </span>
                <button
                    className="btn btn-primary"
                    onClick={handleReExtract}
                    disabled={!canRun}
                    title={!apiKey ? "请先在上方填入 API Key" : !reFile ? "请先选择 Excel 文件" : ""}
                >
                    {reRunning ? "⏳ 提取中..." : "🔄 开始提取"}
                </button>
            </div>

            {/* 结果提示 */}
            {reResult && (
                <div style={{
                    marginTop: 10, padding: "8px 12px", borderRadius: 4, fontSize: 12,
                    background: reResult.status === "ok" ? "#f0fdf4" : "#fef2f2",
                    color: reResult.status === "ok" ? "var(--success)" : "var(--danger)",
                }}>
                    {reResult.status === "ok" ? (
                        <div>
                            ✅ 提取完成：
                            总计 {reResult.total} 条，
                            原有 {reResult.before} 条地点，
                            新增 {reResult.newly} 条，
                            现有 {reResult.after} 条地点
                        </div>
                    ) : (
                        <div>❌ {reResult.message || "提取失败"}</div>
                    )}
                </div>
            )}

            {/* 日志 */}
            {reResult && reResult.logs && reResult.logs.length > 0 && (
                <div style={{
                    marginTop: 8, maxHeight: 160, overflowY: "auto",
                    background: "#f9fafb", borderRadius: 4, padding: "6px 10px",
                    fontSize: 11, fontFamily: "monospace", lineHeight: 1.5
                }}>
                    {reResult.logs.map((log, i) => (
                        <div key={i} style={{color: "var(--text-secondary)"}}>{log}</div>
                    ))}
                </div>
            )}
        </div>
    );
}

// --- 单批次清洗 Tab ---
function BatchTab() {
    // 组件挂载时生成时间戳，始终显示在文件名和勾选标签中
    const initTs = React.useMemo(() => {
        const now = new Date();
        return `${String(now.getMonth()+1).padStart(2,'0')}${String(now.getDate()).padStart(2,'0')}_${String(now.getHours()).padStart(2,'0')}${String(now.getMinutes()).padStart(2,'0')}`;
    }, []);
    const [ts, setTs] = useState(initTs);
    const [source, setSource] = useState("");
    const [output, setOutput] = useState("");
    const [outputName, setOutputName] = useState(`Tenpay_merge_${initTs}.xlsx`);
    const [processMode, setProcessMode] = useState("trades_and_reg");
    const [renameFolders, setRenameFolders] = useState(false);
    const [enableLocation, setEnableLocation] = useState(false);
    const [apiKey, setApiKey] = useState("");
    const [status, setStatus] = useState({ status: "idle", logs: [] });
    const [running, setRunning] = useState(false);
    const timerRef = useRef(null);

    // 轮询状态
    useEffect(() => {
        if (!running) return;
        timerRef.current = setInterval(async () => {
            const s = await callApi('get_batch_status');
            setStatus(s);
            if (s.status === "done" || s.status === "error") {
                setRunning(false);
            }
        }, 300);
        return () => clearInterval(timerRef.current);
    }, [running]);

    const handleSelectSource = async () => {
        const path = await callApi('select_folder');
        if (path) setSource(path);
    };

    const handleSelectOutput = async () => {
        const path = await callApi('select_folder');
        if (path) setOutput(path);
    };

    const handleStart = async () => {
        if (!source || !output) return;
        const includesTrades = processMode !== "reg_only";
        const includesReg = processMode !== "trades";
        // 刷新时间戳 MMDD_HHmm（以点击按钮时刻为准）
        const now = new Date();
        const newTs = `${String(now.getMonth()+1).padStart(2,'0')}${String(now.getDate()).padStart(2,'0')}_${String(now.getHours()).padStart(2,'0')}${String(now.getMinutes()).padStart(2,'0')}`;
        setTs(newTs);

        // 仅注册模式不会生成交易流水 Excel，也不改动交易文件名输入框。
        let finalName = outputName;
        if (includesTrades) {
            const cleanBase = outputName.replace(/\.xlsx$/i, '').replace(/_\d{4}_\d{4}$/, '');
            finalName = `${cleanBase}_${newTs}.xlsx`;
            setOutputName(finalName);
        }

        setStatus({ status: "running", total: 0, current: 0, success: 0, fail: 0, skipped: 0, logs: [], result: {} });
        setRunning(true);
        const result = await callApi(
            'start_batch_process', source, output, finalName, includesReg, newTs,
            includesTrades && enableLocation, includesTrades ? apiKey : "", processMode, renameFolders,
        );
        if (result !== "started") {
            setStatus(s => ({ ...s, status: "error", logs: [...s.logs, `❌ ${result}`] }));
            setRunning(false);
        }
    };

    const total = status.total || 0;
    const done = status.current || 0;
    const pct = total > 0 ? Math.round((done / total) * 100) : 0;
    const isRegOnly = processMode === "reg_only";
    const includesTrades = !isRegOnly;

    return (
        <div>
            {/* 配置区 */}
            <div className="card">
                <div className="card-title">📂 单批次清洗配置</div>
                <div className="form-row">
                    <span className="form-label">数据源文件夹</span>
                    <input className="form-input" value={source} readOnly placeholder="点击右侧按钮选择..." />
                    <button className="btn btn-secondary" onClick={handleSelectSource} disabled={running}>选择</button>
                </div>
                <div className="form-row">
                    <span className="form-label">输出文件夹</span>
                    <input className="form-input" value={output} readOnly placeholder="点击右侧按钮选择..." />
                    <button className="btn btn-secondary" onClick={handleSelectOutput} disabled={running}>选择</button>
                </div>
                <div className="form-row">
                    <span className="form-label">清洗内容</span>
                    <div style={{display: "flex", flexDirection: "column", gap: 6, paddingTop: 4}}>
                        <label style={{display: "flex", alignItems: "center", gap: 8, cursor: "pointer", userSelect: "none"}}>
                            <input type="radio" name="processMode" value="trades_and_reg"
                                   checked={processMode === "trades_and_reg"}
                                   onChange={e => setProcessMode(e.target.value)} disabled={running} />
                            <span style={{fontSize: 13}}>清洗交易流水和注册信息（默认）</span>
                        </label>
                        <label style={{display: "flex", alignItems: "center", gap: 8, cursor: "pointer", userSelect: "none"}}>
                            <input type="radio" name="processMode" value="trades"
                                   checked={processMode === "trades"}
                                   onChange={e => setProcessMode(e.target.value)} disabled={running} />
                            <span style={{fontSize: 13}}>仅清洗交易流水</span>
                        </label>
                        <label style={{display: "flex", alignItems: "center", gap: 8, cursor: "pointer", userSelect: "none"}}>
                            <input type="radio" name="processMode" value="reg_only"
                                   checked={processMode === "reg_only"}
                                   onChange={e => setProcessMode(e.target.value)} disabled={running} />
                            <span style={{fontSize: 13}}>仅清洗注册信息 → <code style={{fontSize: 12}}>TenpayRegInfo_merge_{ts}.xlsx</code></span>
                        </label>
                    </div>
                </div>
                {includesTrades ? (
                    <div className="form-row">
                        <span className="form-label">输出文件名</span>
                        <input
                            className="form-input"
                            value={outputName}
                            onChange={e => setOutputName(e.target.value)}
                            disabled={running}
                            placeholder="Tenpay_merge.xlsx"
                        />
                    </div>
                ) : (
                    <div style={{fontSize: 12, color: "var(--text-secondary)", padding: "4px 0 8px 140px"}}>
                        将只生成注册信息 Excel，不会扫描或输出交易流水。
                    </div>
                )}
                <div className="form-row">
                    <label style={{display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: 13}}>
                        <input type="checkbox" checked={renameFolders} disabled={running}
                               onChange={e => setRenameFolders(e.target.checked)}
                               style={{width: 16, height: 16}} />
                        清洗成功后直接重命名原始数据文件夹（微信号｜绑定姓名｜数据类型）
                    </label>
                </div>
                {includesTrades && (
                <div className="form-row">
                    <label style={{display: "flex", alignItems: "center", gap: 8, cursor: "pointer", userSelect: "none"}}>
                        <input
                            type="checkbox"
                            checked={enableLocation}
                            onChange={e => setEnableLocation(e.target.checked)}
                            disabled={running}
                            style={{width: 16, height: 16, cursor: "pointer"}}
                        />
                        <span style={{fontSize: 13}}>启用地点识别（AI） → 停车缴费「备注2」→「地点」</span>
                    </label>
                </div>
                )}
                {includesTrades && enableLocation && (
                    <div className="form-row">
                        <span className="form-label">DeepSeek API Key</span>
                        <input
                            type="password"
                            className="form-input"
                            value={apiKey}
                            onChange={e => setApiKey(e.target.value)}
                            disabled={running}
                            placeholder="sk-..."
                            style={{fontFamily: "monospace"}}
                        />
                        <a href="https://platform.deepseek.com/api_keys"
                           target="_blank"
                           style={{fontSize: 11, color: "var(--primary)", whiteSpace: "nowrap"}}>
                            📎 申请地址
                        </a>
                    </div>
                )}
                {includesTrades && enableLocation && (
                    <div style={{
                        fontSize: 11, color: "#b45309", lineHeight: 1.6,
                        padding: "6px 10px", background: "#fffbeb",
                        borderRadius: 4, marginTop: 4
                    }}>
                        ⚠️ 地点识别调用 DeepSeek API（deepseek-flash），会产生少量费用。
                        API Key 仅在本次会话内存中保存，关闭窗口后自动清除。
                        提取结果供人工复核，不保证100%准确。
                    </div>
                )}
                {includesTrades && enableLocation && (
                    <div style={{
                        borderTop: "1px solid var(--border)", marginTop: 16, paddingTop: 14
                    }}>
                        <div style={{
                            fontSize: 13, fontWeight: 600, marginBottom: 10,
                            display: "flex", alignItems: "center", gap: 6
                        }}>
                            📍 重新提取地点
                            <span style={{fontSize: 11, color: "var(--text-secondary)", fontWeight: 400}}>
                                对已有 Excel 的「停车缴费」sheet 单独重提
                            </span>
                        </div>
                        <ReExtractPanel apiKey={apiKey} />
                    </div>
                )}
                <div style={{textAlign: "center", marginTop: 12}}>
                    <button className="btn btn-primary btn-lg" onClick={handleStart}
                            disabled={running || !source || !output}>
                        {running ? "⏳ 处理中..." : (isRegOnly ? "📋 开始清洗注册信息" : "🚀 开始处理")}
                    </button>
                </div>
            </div>

            {/* 进度 */}
            {(running || status.status === "done" || status.status === "error") && (
                <div className="card">
                    <div className="card-title">📊 处理进度</div>
                    <div className="progress-container">
                        <div className="progress-bar">
                            <div className="progress-fill" style={{width: `${pct}%`}} />
                        </div>
                    </div>
                    <div className="progress-stats">
                        <span className="stat">进度: <b>{done}/{total}</b></span>
                        <span className="stat">✅ <span className="stat-ok">{status.success || 0}</span></span>
                        <span className="stat">❌ <span className="stat-fail">{status.fail || 0}</span></span>
                        <span className="stat">⏭️ <span className="stat-skip">{status.skipped || 0}</span></span>
                    </div>
                    {status.status === "done" && status.result && (
                        <div style={{marginTop: 12}}>
                            {status.result.rename && (
                                <div style={{fontSize: 13, marginBottom: 8}}>
                                    原始文件夹改名　成功 {status.result.rename.success}　跳过 {status.result.rename.skipped}　失败 {status.result.rename.fail}
                                </div>
                            )}
                            {/* 交易流水结果 */}
                            {status.result.output && (
                            <div style={{padding: 12, background: "#f0fdf4", borderRadius: 6, fontSize: 13, marginBottom: 8}}>
                                <div style={{fontWeight: 600, marginBottom: 4}}>✅ 交易流水清洗完成</div>
                                <div>输出: {status.result.output}</div>
                                <div>📊 总记录: {status.result.rows} 行 | 耗时: {status.result.elapsed} 秒</div>
                                {(status.result.parking_rows > 0) && (
                                    <div>🅿️ 停车缴费: {status.result.parking_rows} 条</div>
                                )}
                            </div>
                            )}
                            {/* 注册信息结果（仅当有 reg 结果时显示） */}
                            {status.result.reg_files !== undefined && (
                                <div style={{padding: 12, background: "#eff6ff", borderRadius: 6, fontSize: 13}}>
                                    <div style={{fontWeight: 600, marginBottom: 4}}>📋 注册信息清洗完成</div>
                                    <div>输出: {status.result.reg_output}</div>
                                    <div>📊 汇总: {status.result.reg_basic_rows} 条 | 变更: {status.result.reg_changes_rows} 条 | 自然人: {status.result.reg_person_rows} 人</div>
                                    <div>文件: {status.result.reg_files} 个 | 成功: {status.result.reg_success} | 耗时: {status.result.reg_elapsed} 秒</div>
                                </div>
                            )}
                        </div>
                    )}
                    {status.status === "error" && (
                        <div style={{marginTop: 12, padding: 12, background: "#fef2f2", borderRadius: 6, fontSize: 13, color: "var(--danger)"}}>
                            ❌ 处理过程中出现错误，请检查日志
                        </div>
                    )}
                </div>
            )}

            {/* 日志 */}
            {status.logs && status.logs.length > 0 && (
                <div className="card">
                    <div style={{display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12}}>
                        <span className="card-title" style={{marginBottom: 0}}>📋 处理日志</span>
                        <button className="btn btn-sm btn-secondary" onClick={() => copyLogsToClipboard(status.logs)}>
                            📋 复制
                        </button>
                    </div>
                    <div className="log-panel">
                        {status.logs.map((log, i) => (
                            <div key={i}>{log}</div>
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
}

// --- 多批次合并 Tab ---
function MergeTab() {
    const [inputFiles, setInputFiles] = useState([]);  // [{path, rows, cols, filename}]
    const [output, setOutput] = useState("");
    const [outputName, setOutputName] = useState("merged.xlsx");
    const [enableLocation, setEnableLocation] = useState(false);
    const [apiKey, setApiKey] = useState("");
    const [status, setStatus] = useState({ status: "idle", logs: [] });
    const [running, setRunning] = useState(false);
    const timerRef = useRef(null);

    useEffect(() => {
        if (!running) return;
        timerRef.current = setInterval(async () => {
            const s = await callApi('get_batch_status');
            setStatus(s);
            if (s.status === "done" || s.status === "error") {
                setRunning(false);
            }
        }, 300);
        return () => clearInterval(timerRef.current);
    }, [running]);

    const handleAddFile = async () => {
        const paths = await callApi('select_files');
        if (!paths) return;
        const fileList = paths.split("|").filter(Boolean);
        for (const fp of fileList) {
            if (!inputFiles.find(f => f.path === fp)) {
                const info = await callApi('get_file_info', fp);
                setInputFiles(prev => [...prev, { path: fp, ...info }]);
            }
        }
    };

    const handleRemove = (path) => {
        setInputFiles(prev => prev.filter(f => f.path !== path));
    };

    const handleSelectOutput = async () => {
        const path = await callApi('select_folder');
        if (path) setOutput(path);
    };

    const handleStart = async () => {
        if (inputFiles.length === 0 || !output) return;
        const outputPath = outputName.endsWith('.xlsx') ? outputName : outputName + '.xlsx';
        const fullOutput = output + '\\' + outputPath;
        const filesStr = inputFiles.map(f => f.path).join("|");
        setRunning(true);
        setStatus({ status: "running", total: 0, current: 0, success: 0, fail: 0, skipped: 0, logs: [], result: {} });
        const result = await callApi('start_merge_process', filesStr, fullOutput, enableLocation, apiKey);
        if (result !== "started") {
            setStatus(s => ({ ...s, status: "error", logs: [...s.logs, `❌ ${result}`] }));
            setRunning(false);
        }
    };

    const totalRows = inputFiles.reduce((sum, f) => sum + (f.rows || 0), 0);

    return (
        <div>
            {/* 文件列表 */}
            <div className="card">
                <div className="card-title">📦 批次文件列表 ({inputFiles.length} 个, 共 {totalRows} 行)</div>
                {inputFiles.length > 0 ? (
                    <div className="file-list">
                        {inputFiles.map((f, i) => (
                            <div className="file-item" key={i}>
                                <span className="file-name">📄 {f.filename || f.path.split('\\').pop().split('/').pop()}</span>
                                <span className="file-info">{f.rows} 行 · {f.cols} 列</span>
                                <button className="btn btn-danger" onClick={() => handleRemove(f.path)} disabled={running}>
                                    移除
                                </button>
                            </div>
                        ))}
                    </div>
                ) : (
                    <div style={{padding: 20, textAlign: "center", color: "var(--text-secondary)", fontSize: 13}}>
                        尚未添加任何批次文件
                    </div>
                )}
                <button className="file-add" onClick={handleAddFile} disabled={running}>
                    + 添加批次文件
                </button>
            </div>

            {/* 输出 */}
            <div className="card">
                <div className="card-title">💾 输出设置</div>
                <div className="form-row">
                    <span className="form-label">输出文件夹</span>
                    <input className="form-input" value={output} readOnly placeholder="点击右侧按钮选择..." />
                    <button className="btn btn-secondary" onClick={handleSelectOutput} disabled={running}>选择</button>
                </div>
                <div className="form-row">
                    <span className="form-label">输出文件名</span>
                    <input
                        className="form-input"
                        value={outputName}
                        onChange={e => setOutputName(e.target.value)}
                        disabled={running}
                        placeholder="merged.xlsx"
                    />
                </div>
                <div className="form-row">
                    <label style={{display: "flex", alignItems: "center", gap: 8, cursor: "pointer", userSelect: "none"}}>
                        <input
                            type="checkbox"
                            checked={enableLocation}
                            onChange={e => setEnableLocation(e.target.checked)}
                            disabled={running}
                            style={{width: 16, height: 16, cursor: "pointer"}}
                        />
                        <span style={{fontSize: 13}}>启用地点识别（AI） → 停车缴费「备注2」→「地点」</span>
                    </label>
                </div>
                {enableLocation && (
                    <div className="form-row">
                        <span className="form-label">DeepSeek API Key</span>
                        <input
                            type="password"
                            className="form-input"
                            value={apiKey}
                            onChange={e => setApiKey(e.target.value)}
                            disabled={running}
                            placeholder="sk-..."
                            style={{fontFamily: "monospace"}}
                        />
                        <a href="https://platform.deepseek.com/api_keys"
                           target="_blank"
                           style={{fontSize: 11, color: "var(--primary)", whiteSpace: "nowrap"}}>
                            📎 申请地址
                        </a>
                    </div>
                )}
                {enableLocation && (
                    <div style={{
                        fontSize: 11, color: "#b45309", lineHeight: 1.6,
                        padding: "6px 10px", background: "#fffbeb",
                        borderRadius: 4, marginTop: 4
                    }}>
                        ⚠️ 已有人工修正的地点值不会被覆盖，仅对缺失地点调用 API 提取。
                    </div>
                )}
                <div style={{textAlign: "center", marginTop: 12}}>
                    <button className="btn btn-primary btn-lg" onClick={handleStart}
                            disabled={running || inputFiles.length === 0 || !output}>
                        {running ? "⏳ 合并中..." : "🔄 开始合并"}
                    </button>
                </div>
            </div>

            {/* 进度与日志 */}
            {status.logs && status.logs.length > 0 && (
                <div className="card">
                    <div style={{display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12}}>
                        <span className="card-title" style={{marginBottom: 0}}>📋 合并进度</span>
                        <button className="btn btn-sm btn-secondary" onClick={() => copyLogsToClipboard(status.logs)}>
                            📋 复制
                        </button>
                    </div>
                    <div className="log-panel">
                        {status.logs.map((log, i) => (
                            <div key={i}>{log}</div>
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
}

// --- 停车配置 Tab ---
function ParkingConfigTab() {
    const [config, setConfig] = useState(null);
    const [newInclude, setNewInclude] = useState("");
    const [newExclude, setNewExclude] = useState("");
    const [newOpponent, setNewOpponent] = useState("");
    const [saveMsg, setSaveMsg] = useState("");
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        loadConfig();
    }, []);

    async function loadConfig() {
        setLoading(true);
        try {
            const cfg = await callApi('get_parking_config');
            if (cfg && !cfg.error) {
                setConfig(cfg);
            } else {
                setSaveMsg("加载配置失败: " + (cfg?.error || "未知错误"));
            }
        } catch (e) {
            setSaveMsg("加载配置失败: " + (e.message || e));
        }
        setLoading(false);
    }

    function addKeyword(group, value) {
        const v = value.trim();
        if (!v) return;
        if (config[group].includes(v)) return;  // 不重复添加
        setConfig(prev => ({
            ...prev,
            [group]: [...prev[group], v]
        }));
        setSaveMsg("");
    }

    function removeKeyword(group, index) {
        setConfig(prev => ({
            ...prev,
            [group]: prev[group].filter((_, i) => i !== index)
        }));
        setSaveMsg("");
    }

    async function handleSave() {
        setSaveMsg("");
        const result = await callApi('save_parking_config', config);
        if (result === "ok") {
            setSaveMsg("✅ 配置已保存");
            setTimeout(() => setSaveMsg(""), 3000);
        } else {
            setSaveMsg("❌ " + result);
        }
    }

    if (loading) {
        return <div className="card"><div style={{textAlign:"center", padding:40, color:"var(--text-secondary)"}}>加载中...</div></div>;
    }

    if (!config) {
        return <div className="card"><div style={{textAlign:"center", padding:40, color:"var(--danger)"}}>{saveMsg || "加载配置失败"}</div></div>;
    }

    const includeKw = config["备注2关键词"] || [];
    const excludeKw = config["排除关键词"] || [];
    const opponentKw = config["对手侧账户名称关键词"] || [];

    return (
        <div>
            {/* 筛选逻辑流程图 */}
            <div className="card">
                <div className="card-title">📐 停车缴费识别逻辑</div>
                <div className="logic-flow">
                    <div className="flow-row">
                        <span style={{fontWeight:600}}>📝 备注2 / 备注1</span>
                        <span style={{color:"var(--text-secondary)"}}>文本内容</span>
                    </div>
                    <div className="flow-indent">
                        <div className="flow-row">
                            <span className="flow-arrow">↓</span>
                            <span>包含任一 </span>
                            <span className="flow-label flow-label-include">包含关键词</span>
                        </div>
                        <div className="flow-row">
                            <span className="flow-arrow">↓</span>
                            <span>不包含任一 </span>
                            <span className="flow-label flow-label-exclude">排除关键词</span>
                        </div>
                    </div>
                    <div className="flow-row">
                        <span className="flow-arrow" style={{marginLeft:20}}>→</span>
                        <span className="flow-result">识别为停车缴费</span>
                        <span style={{color:"var(--text-secondary)"}}>──┐</span>
                    </div>
                    <div className="flow-branch">
                        <div className="flow-row">
                            <span style={{fontWeight:600}}>🏦 对手侧账户名称</span>
                            <span style={{color:"var(--text-secondary)"}}>文本内容</span>
                        </div>
                        <div className="flow-indent">
                            <div className="flow-row">
                                <span className="flow-arrow">↓</span>
                                <span>包含任一 </span>
                                <span className="flow-label flow-label-opponent">对手侧关键词</span>
                            </div>
                        </div>
                        <div className="flow-row">
                            <span className="flow-arrow" style={{marginLeft:20}}>→</span>
                            <span className="flow-result">识别为停车缴费</span>
                            <span style={{color:"var(--text-secondary)"}}>──┘</span>
                        </div>
                    </div>
                    <div style={{borderTop:"1px solid var(--border)", margin:"10px 0"}}></div>
                    <div className="flow-row">
                        <span className="flow-arrow">↓</span>
                        <span>合并去重 → 提取车牌号</span>
                    </div>
                    <div className="flow-indent">
                        <div className="flow-row">
                            <span>车牌提取失败 + 备注含省份简称 → </span>
                            <span className="flow-label flow-label-yellow">🟡 整行标黄</span>
                            <span style={{color:"var(--text-secondary)", fontSize:12}}>（人工复核）</span>
                        </div>
                    </div>
                </div>
            </div>

            {/* 包含关键词 */}
            <div className="card">
                <div className="card-title">
                    <span className="flow-label flow-label-include" style={{marginRight:8}}>包含</span>
                    备注2/备注1 包含关键词
                    <span style={{fontSize:12, color:"var(--text-secondary)", fontWeight:400, marginLeft:8}}>
                        备注中包含任一关键词即识别为停车缴费候选
                    </span>
                </div>
                <div className="keyword-tags">
                    {includeKw.length === 0 ? (
                        <span className="keyword-empty">暂无关键词</span>
                    ) : (
                        includeKw.map((kw, i) => (
                            <span className="keyword-tag" key={i}>
                                {kw}
                                <span className="tag-remove" onClick={() => removeKeyword("备注2关键词", i)}>×</span>
                            </span>
                        ))
                    )}
                </div>
                <div className="keyword-input-row">
                    <input
                        className="form-input"
                        value={newInclude}
                        onChange={e => setNewInclude(e.target.value)}
                        onKeyDown={e => { if (e.key === "Enter") { addKeyword("备注2关键词", newInclude); setNewInclude(""); } }}
                        placeholder="输入新关键词，回车添加"
                    />
                    <button className="btn btn-primary btn-sm" onClick={() => { addKeyword("备注2关键词", newInclude); setNewInclude(""); }}>
                        + 添加
                    </button>
                </div>
            </div>

            {/* 排除关键词 */}
            <div className="card">
                <div className="card-title">
                    <span className="flow-label flow-label-exclude" style={{marginRight:8}}>排除</span>
                    备注2/备注1 排除关键词
                    <span style={{fontSize:12, color:"var(--text-secondary)", fontWeight:400, marginLeft:8}}>
                        备注中包含任一排除关键词则跳过（即使命中了包含关键词）
                    </span>
                </div>
                <div className="keyword-tags">
                    {excludeKw.length === 0 ? (
                        <span className="keyword-empty">暂无排除关键词（不过滤）</span>
                    ) : (
                        excludeKw.map((kw, i) => (
                            <span className="keyword-tag" key={i}>
                                {kw}
                                <span className="tag-remove" onClick={() => removeKeyword("排除关键词", i)}>×</span>
                            </span>
                        ))
                    )}
                </div>
                <div className="keyword-input-row">
                    <input
                        className="form-input"
                        value={newExclude}
                        onChange={e => setNewExclude(e.target.value)}
                        onKeyDown={e => { if (e.key === "Enter") { addKeyword("排除关键词", newExclude); setNewExclude(""); } }}
                        placeholder="输入要排除的关键词，回车添加"
                    />
                    <button className="btn btn-primary btn-sm" onClick={() => { addKeyword("排除关键词", newExclude); setNewExclude(""); }}>
                        + 添加
                    </button>
                </div>
            </div>

            {/* 对手侧关键词 */}
            <div className="card">
                <div className="card-title">
                    <span className="flow-label flow-label-opponent" style={{marginRight:8}}>对手侧</span>
                    对手侧账户名称 关键词
                    <span style={{fontSize:12, color:"var(--text-secondary)", fontWeight:400, marginLeft:8}}>
                        对手侧账户名称包含任一关键词即识别为停车缴费
                    </span>
                </div>
                <div className="keyword-tags">
                    {opponentKw.length === 0 ? (
                        <span className="keyword-empty">暂无关键词</span>
                    ) : (
                        opponentKw.map((kw, i) => (
                            <span className="keyword-tag" key={i}>
                                {kw}
                                <span className="tag-remove" onClick={() => removeKeyword("对手侧账户名称关键词", i)}>×</span>
                            </span>
                        ))
                    )}
                </div>
                <div className="keyword-input-row">
                    <input
                        className="form-input"
                        value={newOpponent}
                        onChange={e => setNewOpponent(e.target.value)}
                        onKeyDown={e => { if (e.key === "Enter") { addKeyword("对手侧账户名称关键词", newOpponent); setNewOpponent(""); } }}
                        placeholder="输入对手侧关键词，回车添加"
                    />
                    <button className="btn btn-primary btn-sm" onClick={() => { addKeyword("对手侧账户名称关键词", newOpponent); setNewOpponent(""); }}>
                        + 添加
                    </button>
                </div>
            </div>

            {/* 保存 */}
            <div style={{textAlign: "center", marginBottom: 16}}>
                <button className="btn btn-primary btn-lg" onClick={handleSave}>
                    💾 保存配置
                </button>
                {saveMsg && (
                    <div style={{
                        marginTop: 8,
                        fontSize: 13,
                        color: saveMsg.startsWith("✅") ? "var(--success)" : "var(--danger)"
                    }}>
                        {saveMsg}
                    </div>
                )}
            </div>
        </div>
    );
}

// --- 时段配置 Tab ---
function TimePeriodTab() {
    const [config, setConfig] = useState(null);
    const [periods, setPeriods] = useState([]);
    const [saveMsg, setSaveMsg] = useState("");
    const [loading, setLoading] = useState(true);
    const [newName, setNewName] = useState("");
    const [newStart, setNewStart] = useState("");
    const [newEnd, setNewEnd] = useState("");

    useEffect(() => {
        loadConfig();
    }, []);

    async function loadConfig() {
        setLoading(true);
        try {
            const cfg = await callApi('get_time_period_config');
            if (cfg && !cfg.error) {
                setConfig(cfg);
                setPeriods(cfg["时段"] ? cfg["时段"].map((p, i) => ({ ...p, _id: i })) : []);
            } else {
                setSaveMsg("加载配置失败: " + (cfg?.error || "未知错误"));
            }
        } catch (e) {
            setSaveMsg("加载配置失败: " + (e.message || e));
        }
        setLoading(false);
    }

    /** 归一化时间字符串中的冒号（全角 → 半角） */
    function normColon(value) {
        return value.replace(/：/g, ":");
    }

    function updatePeriod(index, field, value) {
        // 时间字段自动归一化冒号
        const normalized = (field === "start" || field === "end") ? normColon(value) : value;
        setPeriods(prev => prev.map((p, i) => i === index ? { ...p, [field]: normalized } : p));
        setSaveMsg("");
    }

    function removePeriod(index) {
        setPeriods(prev => prev.filter((_, i) => i !== index));
        setSaveMsg("");
    }

    function addPeriod() {
        const name = newName.trim();
        // 归一化冒号
        const start = normColon(newStart.trim());
        const end = normColon(newEnd.trim());
        if (!name || !start || !end) return;
        // 验证时间格式 HH:MM（半角冒号）
        const timeRe = /^\d{1,2}:\d{2}$/;
        if (!timeRe.test(start) || !timeRe.test(end)) {
            setSaveMsg("❌ 时间格式应为 HH:MM（如 06:00）");
            return;
        }
        // 验证开始 < 结束
        const startMin = parseTime(start);
        const endMin = parseTime(end);
        if (startMin < 0 || endMin < 0 || startMin >= endMin) {
            setSaveMsg("❌ 开始时间必须小于结束时间");
            return;
        }
        setPeriods(prev => [...prev, { name, start, end, _id: Date.now() }]);
        setNewName("");
        setNewStart("");
        setNewEnd("");
        setSaveMsg("");
    }

    async function handleSave() {
        setSaveMsg("");
        const toSave = {
            "时段": periods.map(({ name, start, end }) => ({ name, start, end }))
        };
        const result = await callApi('save_time_period_config', toSave);
        if (result === "ok") {
            setConfig(toSave);
            setSaveMsg("✅ 配置已保存");
            setTimeout(() => setSaveMsg(""), 3000);
        } else {
            setSaveMsg("❌ " + result);
        }
    }

    if (loading) {
        return <div className="card"><div style={{textAlign:"center", padding:40, color:"var(--text-secondary)"}}>加载中...</div></div>;
    }

    return (
        <div>
            {/* 分类逻辑流程图 */}
            <div className="card">
                <div className="card-title">📐 时间分类逻辑</div>
                <div className="logic-flow">
                    <div className="flow-row">
                        <span style={{fontWeight:600}}>⏰ 时间列</span>
                        <span style={{color:"var(--text-secondary)"}}>（HH:MM / HH:MM:SS 格式）</span>
                    </div>
                    <div className="flow-indent">
                        <div className="flow-row">
                            <span className="flow-arrow">↓</span>
                            <span>解析为分钟数（0 ~ 1439）</span>
                        </div>
                        <div className="flow-row">
                            <span className="flow-arrow">↓</span>
                            <span>按配置顺序依次匹配时段</span>
                        </div>
                        <div className="flow-row">
                            <span className="flow-arrow">↓</span>
                            <span>start ≤ 分钟数 &lt; end → 命中</span>
                        </div>
                    </div>
                    <div className="flow-row">
                        <span className="flow-arrow" style={{marginLeft:20}}>→</span>
                        <span className="flow-result">写入「时段」列</span>
                        <span style={{color:"var(--text-secondary)", fontSize:12}}>（明细表最右侧，备注2 之后）</span>
                    </div>
                    <div style={{borderTop:"1px solid var(--border)", margin:"10px 0"}}></div>
                    <div className="flow-row">
                        <span style={{color:"var(--text-secondary)"}}>未命中任何时段 → </span>
                        <span className="flow-label flow-label-exclude">未知</span>
                    </div>
                </div>
            </div>

            {/* 时段列表编辑 */}
            <div className="card">
                <div className="card-title">
                    ⏰ 时段配置
                    <span style={{fontSize:12, color:"var(--text-secondary)", fontWeight:400, marginLeft:8}}>
                        按数组顺序匹配（第一个命中即返回）
                    </span>
                </div>

                {periods.length === 0 ? (
                    <div style={{padding: 20, textAlign: "center", color: "var(--text-secondary)", fontSize: 13}}>
                        暂无时段配置，请添加
                    </div>
                ) : (
                    <div style={{marginBottom: 12}}>
                        {/* 表头 */}
                        <div className="time-period-row time-period-header">
                            <span style={{flex: 1, fontSize: 12, color: "var(--text-secondary)", fontWeight: 500}}>时段名称</span>
                            <span style={{width: 80, fontSize: 12, color: "var(--text-secondary)", fontWeight: 500, textAlign: "center"}}>开始</span>
                            <span style={{width: 30, textAlign: "center", color: "var(--text-secondary)"}}>~</span>
                            <span style={{width: 80, fontSize: 12, color: "var(--text-secondary)", fontWeight: 500, textAlign: "center"}}>结束</span>
                            <span style={{width: 50}}></span>
                        </div>
                        {periods.map((p, i) => (
                            <div className="time-period-row" key={p._id}>
                                <input
                                    className="form-input"
                                    style={{flex: 1}}
                                    value={p.name}
                                    onChange={e => updatePeriod(i, "name", e.target.value)}
                                    placeholder="时段名称"
                                />
                                <input
                                    className="form-input time-input"
                                    value={p.start}
                                    onChange={e => updatePeriod(i, "start", e.target.value)}
                                    placeholder="HH:MM"
                                />
                                <span style={{width: 30, textAlign: "center", color: "var(--text-secondary)"}}>~</span>
                                <input
                                    className="form-input time-input"
                                    value={p.end}
                                    onChange={e => updatePeriod(i, "end", e.target.value)}
                                    placeholder="HH:MM"
                                />
                                <button
                                    className="btn btn-danger"
                                    style={{width: 50}}
                                    onClick={() => removePeriod(i)}
                                    title="删除此时段"
                                >×</button>
                            </div>
                        ))}
                    </div>
                )}

                {/* 添加新时段 */}
                <div style={{borderTop: "1px solid var(--border)", paddingTop: 12}}>
                    <div style={{fontSize: 12, color: "var(--text-secondary)", marginBottom: 8}}>+ 添加新时段</div>
                    <div className="time-period-row">
                        <input
                            className="form-input"
                            style={{flex: 1}}
                            value={newName}
                            onChange={e => setNewName(e.target.value)}
                            onKeyDown={e => { if (e.key === "Enter") addPeriod(); }}
                            placeholder="时段名称"
                        />
                        <input
                            className="form-input time-input"
                            value={newStart}
                            onChange={e => setNewStart(normColon(e.target.value))}
                            placeholder="HH:MM"
                        />
                        <span style={{width: 30, textAlign: "center", color: "var(--text-secondary)"}}>~</span>
                        <input
                            className="form-input time-input"
                            value={newEnd}
                            onChange={e => setNewEnd(normColon(e.target.value))}
                            placeholder="HH:MM"
                        />
                        <button className="btn btn-primary btn-sm" style={{width: 50}} onClick={addPeriod}>
                            + 添加
                        </button>
                    </div>
                </div>
            </div>

            {/* 保存 */}
            <div style={{textAlign: "center", marginBottom: 16}}>
                <button className="btn btn-primary btn-lg" onClick={handleSave}>
                    💾 保存配置
                </button>
                {saveMsg && (
                    <div style={{
                        marginTop: 8,
                        fontSize: 13,
                        color: saveMsg.startsWith("✅") ? "var(--success)" : "var(--danger)"
                    }}>
                        {saveMsg}
                    </div>
                )}
            </div>
        </div>
    );
}

// --- 特殊交易配置 Tab ---
function SpecialFilterConfigTab() {
    const [config, setConfig] = useState(null);
    const [inputs, setInputs] = useState({
        "特殊日期": "",
        "金额模式": "",
        "备注关键词": "",
        "对手侧账户名称关键词": "",
    });
    const [saveMsg, setSaveMsg] = useState("");
    const [loading, setLoading] = useState(true);

    useEffect(() => { loadConfig(); }, []);

    async function loadConfig(showLoading = true) {
        if (showLoading) setLoading(true);
        try {
            const cfg = await callApi('get_special_filter_config');
            if (cfg && !cfg.error) {
                setConfig(cfg);
            } else {
                setSaveMsg("加载配置失败: " + (cfg?.error || "未知错误"));
            }
        } catch (e) {
            setSaveMsg("加载配置失败: " + (e.message || e));
        }
        if (showLoading) setLoading(false);
    }

    function normalizeDate(value) {
        const match = value.trim().match(/^(\d{1,2})-(\d{1,2})$/);
        if (!match) return null;
        const month = Number(match[1]);
        const day = Number(match[2]);
        const date = new Date(2000, month - 1, day);
        if (date.getMonth() !== month - 1 || date.getDate() !== day) return null;
        return `${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
    }

    function toggleRule(field) {
        setConfig(prev => ({ ...prev, [field]: !prev[field] }));
        setSaveMsg("");
    }

    function removeItem(field, index) {
        setConfig(prev => ({
            ...prev,
            [field]: (prev[field] || []).filter((_, i) => i !== index),
        }));
        setSaveMsg("");
    }

    function addItem(field) {
        let value = (inputs[field] || "").trim();
        if (!value) return;
        if (field === "特殊日期") {
            value = normalizeDate(value);
            if (!value) {
                setSaveMsg("❌ 特殊日期格式无效，应为 M-D 或 MM-DD");
                return;
            }
        }
        if (field === "金额模式" && !/^\d+(?:\.\d{1,2})?$/.test(value)) {
            setSaveMsg("❌ 金额模式仅支持数字和最多两位小数");
            return;
        }
        if ((config[field] || []).includes(value)) {
            setSaveMsg("❌ 该条目已存在");
            return;
        }
        setConfig(prev => ({ ...prev, [field]: [...(prev[field] || []), value] }));
        setInputs(prev => ({ ...prev, [field]: "" }));
        setSaveMsg("");
    }

    function validateBeforeSave() {
        const rules = [
            ["启用特殊日期", "特殊日期"],
            ["启用特殊金额", "金额模式"],
            ["启用特殊备注", "备注关键词"],
            ["启用特殊对手方", "对手侧账户名称关键词"],
        ];
        for (const [enabledField, listField] of rules) {
            if (config[enabledField] && !(config[listField] || []).length) {
                return `启用“${listField}”时至少需要一个条目`;
            }
        }
        return "";
    }

    async function handleSave() {
        const error = validateBeforeSave();
        if (error) {
            setSaveMsg("❌ " + error);
            return;
        }
        const result = await callApi('save_special_filter_config', config);
        if (result === "ok") {
            await loadConfig(false);
            setSaveMsg("✅ 配置已保存，后续处理将使用新规则");
            setTimeout(() => setSaveMsg(""), 3000);
        } else {
            setSaveMsg("❌ " + result);
        }
    }

    function RuleCard({ title, description, enabledField, listField, placeholder }) {
        const values = config[listField] || [];
        return (
            <div className="card">
                <div className="card-title" style={{display:"flex", justifyContent:"space-between", alignItems:"center", gap:12}}>
                    <span>{title}</span>
                    <label style={{fontSize:13, fontWeight:400, display:"flex", alignItems:"center", gap:6, cursor:"pointer"}}>
                        <input type="checkbox" checked={!!config[enabledField]} onChange={() => toggleRule(enabledField)} />
                        {config[enabledField] ? "已启用" : "已停用"}
                    </label>
                </div>
                <div style={{fontSize:12, color:"var(--text-secondary)", marginBottom:12}}>{description}</div>
                <div className="keyword-tags">
                    {values.length === 0 ? (
                        <span className="keyword-empty">暂无条目</span>
                    ) : values.map((value, index) => (
                        <span className="keyword-tag" key={`${listField}-${value}`}>
                            {value}
                            <span className="tag-remove" onClick={() => removeItem(listField, index)}>×</span>
                        </span>
                    ))}
                </div>
                <div className="keyword-input-row">
                    <input
                        className="form-input"
                        value={inputs[listField] || ""}
                        onChange={e => setInputs(prev => ({ ...prev, [listField]: e.target.value }))}
                        onKeyDown={e => { if (e.key === "Enter") addItem(listField); }}
                        placeholder={placeholder}
                    />
                    <button className="btn btn-primary btn-sm" onClick={() => addItem(listField)}>+ 添加</button>
                </div>
            </div>
        );
    }

    if (loading) {
        return <div className="card"><div style={{textAlign:"center", padding:40, color:"var(--text-secondary)"}}>加载中...</div></div>;
    }
    if (!config) {
        return <div className="card"><div style={{textAlign:"center", padding:40, color:"var(--danger)"}}>{saveMsg || "加载配置失败"}</div></div>;
    }

    return (
        <div>
            <div className="card">
                <div className="card-title">💝 特殊交易筛选逻辑</div>
                <div className="logic-flow">
                    <div className="flow-row"><span>以下四类规则中任意一类命中，即写入“特殊交易”工作表。</span></div>
                    <div className="flow-row"><span style={{color:"var(--text-secondary)"}}>关闭规则不会删除已填写的条目，重新启用后可继续使用。</span></div>
                </div>
            </div>
            <RuleCard title="📅 特殊日期" description="按每年重复的月日匹配，例如 02-14、05-20。" enabledField="启用特殊日期" listField="特殊日期" placeholder="输入 M-D 或 MM-DD，回车添加" />
            <RuleCard title="💰 特殊金额" description="交易金额格式化为两位小数后，包含任一数字模式即命中。" enabledField="启用特殊金额" listField="金额模式" placeholder="输入 520、1314、66.66 等模式" />
            <RuleCard title="📝 特殊备注" description="仅检查备注2，包含任一关键词即命中。" enabledField="启用特殊备注" listField="备注关键词" placeholder="输入备注2关键词，回车添加" />
            <RuleCard title="🏦 对手侧账户名称" description="对手侧账户名称包含任一关键词即命中，默认启用，并预置桑拿、足浴、休闲、会所等关注关键词。" enabledField="启用特殊对手方" listField="对手侧账户名称关键词" placeholder="输入对手侧账户名称关键词" />
            <div style={{textAlign:"center", marginBottom:16}}>
                <button className="btn btn-primary btn-lg" onClick={handleSave}>💾 保存配置</button>
                {saveMsg && (
                    <div style={{marginTop:8, fontSize:13, color:saveMsg.startsWith("✅") ? "var(--success)" : "var(--danger)"}}>{saveMsg}</div>
                )}
            </div>
        </div>
    );
}
// --- 疑似麻友配置 Tab ---
function MahjongConfigTab() {
    const [config, setConfig] = useState(null);
    const [saveMsg, setSaveMsg] = useState("");
    const [loading, setLoading] = useState(true);
    const [newMerchant, setNewMerchant] = useState("");
    const [newNote, setNewNote] = useState("");

    useEffect(() => {
        loadConfig();
    }, []);

    async function loadConfig() {
        setLoading(true);
        try {
            const cfg = await callApi('get_mahjong_config');
            if (cfg && !cfg.error) {
                setConfig(cfg);
            } else {
                setSaveMsg("加载配置失败: " + (cfg?.error || "未知错误"));
            }
        } catch (e) {
            setSaveMsg("加载配置失败: " + (e.message || e));
        }
        setLoading(false);
    }

    function normColon(value) {
        return value.replace(/：/g, ":");
    }

    function updateField(field, value) {
        const normalized = field.includes("时间") ? normColon(value) : value;
        setConfig(prev => ({ ...prev, [field]: normalized }));
        setSaveMsg("");
    }

    function updateNumber(field, value) {
        const parsed = parseInt(value, 10);
        setConfig(prev => ({ ...prev, [field]: isNaN(parsed) ? "" : parsed }));
        setSaveMsg("");
    }

    function addListItem(field, value, clearSetter) {
        const v = value.trim();
        if (!v) return;
        if ((config[field] || []).includes(v)) return;
        setConfig(prev => ({ ...prev, [field]: [...(prev[field] || []), v] }));
        clearSetter("");
        setSaveMsg("");
    }

    function removeListItem(field, index) {
        setConfig(prev => ({ ...prev, [field]: (prev[field] || []).filter((_, i) => i !== index) }));
        setSaveMsg("");
    }

    function validateBeforeSave() {
        const startMin = parseTime(config["分析开始时间"]);
        const endMin = parseTime(config["分析结束时间"]);
        if (startMin < 0 || endMin < 0) return "时间格式应为 HH:MM";
        if (startMin === endMin) return "开始时间和结束时间不能相同";
        if (Number(config["单晚最多对手方数"]) < Number(config["单晚最少对手方数"])) {
            return "单晚最多对手方数不能小于单晚最少对手方数";
        }
        return "";
    }

    async function handleSave() {
        setSaveMsg("");
        const err = validateBeforeSave();
        if (err) {
            setSaveMsg("❌ " + err);
            return;
        }
        const result = await callApi('save_mahjong_config', config);
        if (result === "ok") {
            setSaveMsg("✅ 配置已保存");
            setTimeout(() => setSaveMsg(""), 3000);
        } else {
            setSaveMsg("❌ " + result);
        }
    }

    if (loading) {
        return <div className="card"><div style={{textAlign:"center", padding:40, color:"var(--text-secondary)"}}>加载中...</div></div>;
    }
    if (!config) {
        return <div className="card"><div style={{textAlign:"center", padding:40, color:"var(--danger)"}}>{saveMsg || "加载配置失败"}</div></div>;
    }

    const merchantKw = config["商户排除关键词"] || [];
    const noteMatch = config["备注1匹配"] || [];
    const purposeMatch = config["交易用途类型匹配"] || [];

    return (
        <div>
            <div className="card">
                <div className="card-title">🀄 疑似麻友识别逻辑</div>
                <div className="logic-flow">
                    <div className="flow-row">
                        <span className="flow-label flow-label-include">基础筛选</span>
                        <span>交易用途类型 = {purposeMatch.join(" / ")}</span>
                        <span>备注1 = {noteMatch.join(" / ")}</span>
                    </div>
                    <div className="flow-indent">
                        <div className="flow-row">
                            <span className="flow-arrow">↓</span>
                            <span>仅分析 {config["分析开始时间"]} ~ {config["分析结束时间"]} 的夜间交易，支持跨日</span>
                        </div>
                        <div className="flow-row">
                            <span className="flow-arrow">↓</span>
                            <span>同一晚满足 {config["单晚最少对手方数"]}-{config["单晚最多对手方数"]} 个自然人对手方</span>
                        </div>
                        <div className="flow-row">
                            <span className="flow-arrow">↓</span>
                            <span>至少 {config["圈子最少对手方数"]} 个跨夜重复对手方共同出现，且不少于 {config["最少出现天数"]} 晚</span>
                        </div>
                    </div>
                    <div className="flow-row">
                        <span className="flow-arrow" style={{marginLeft:20}}>→</span>
                        <span className="flow-result">输出疑似麻友明细、对手方统计、圈子统计</span>
                    </div>
                    <div style={{borderTop:"1px solid var(--border)", margin:"10px 0"}}></div>
                    <div className="flow-row">
                        <span style={{color:"var(--text-secondary)"}}>金额不参与命中或排除，仅用于统计和排序。</span>
                    </div>
                </div>
            </div>

            <div className="card">
                <div className="card-title">⏱️ 分析时段与重复阈值</div>
                <div className="time-period-row">
                    <span className="form-label">分析时段</span>
                    <input
                        className="form-input time-input"
                        value={config["分析开始时间"] || ""}
                        onChange={e => updateField("分析开始时间", e.target.value)}
                        placeholder="20:00"
                    />
                    <span style={{width: 30, textAlign: "center", color: "var(--text-secondary)"}}>~</span>
                    <input
                        className="form-input time-input"
                        value={config["分析结束时间"] || ""}
                        onChange={e => updateField("分析结束时间", e.target.value)}
                        placeholder="02:00"
                    />
                    <span style={{fontSize:12, color:"var(--text-secondary)"}}>结束时间小于开始时间时按跨日处理</span>
                </div>
                <div className="time-period-row">
                    <span className="form-label">单晚人数</span>
                    <input
                        className="form-input time-input"
                        type="number"
                        min="1"
                        value={config["单晚最少对手方数"] ?? ""}
                        onChange={e => updateNumber("单晚最少对手方数", e.target.value)}
                    />
                    <span style={{width: 30, textAlign: "center", color: "var(--text-secondary)"}}>~</span>
                    <input
                        className="form-input time-input"
                        type="number"
                        min="1"
                        value={config["单晚最多对手方数"] ?? ""}
                        onChange={e => updateNumber("单晚最多对手方数", e.target.value)}
                    />
                    <span style={{fontSize:12, color:"var(--text-secondary)"}}>用于排除过少或过散的夜间交易</span>
                </div>
                <div className="time-period-row">
                    <span className="form-label">固定圈子</span>
                    <input
                        className="form-input time-input"
                        type="number"
                        min="1"
                        value={config["圈子最少对手方数"] ?? ""}
                        onChange={e => updateNumber("圈子最少对手方数", e.target.value)}
                    />
                    <span style={{fontSize:12, color:"var(--text-secondary)"}}>个重复对手方共同出现</span>
                    <input
                        className="form-input time-input"
                        type="number"
                        min="1"
                        value={config["最少出现天数"] ?? ""}
                        onChange={e => updateNumber("最少出现天数", e.target.value)}
                    />
                    <span style={{fontSize:12, color:"var(--text-secondary)"}}>晚以上</span>
                </div>
            </div>

            <div className="card">
                <div className="card-title">
                    <span className="flow-label flow-label-exclude" style={{marginRight:8}}>排除</span>
                    商户/机构关键词
                    <span style={{fontSize:12, color:"var(--text-secondary)", fontWeight:400, marginLeft:8}}>
                        对手侧账户名称包含任一关键词则不视为自然人
                    </span>
                </div>
                <div className="keyword-tags">
                    {merchantKw.length === 0 ? (
                        <span className="keyword-empty">暂无关键词</span>
                    ) : (
                        merchantKw.map((kw, i) => (
                            <span className="keyword-tag" key={i}>
                                {kw}
                                <span className="tag-remove" onClick={() => removeListItem("商户排除关键词", i)}>×</span>
                            </span>
                        ))
                    )}
                </div>
                <div className="keyword-input-row">
                    <input
                        className="form-input"
                        value={newMerchant}
                        onChange={e => setNewMerchant(e.target.value)}
                        onKeyDown={e => { if (e.key === "Enter") addListItem("商户排除关键词", newMerchant, setNewMerchant); }}
                        placeholder="输入商户/机构关键词，回车添加"
                    />
                    <button className="btn btn-primary btn-sm" onClick={() => addListItem("商户排除关键词", newMerchant, setNewMerchant)}>
                        + 添加
                    </button>
                </div>
            </div>

            <div className="card">
                <div className="card-title">
                    <span className="flow-label flow-label-include" style={{marginRight:8}}>备注1</span>
                    转账/红包备注匹配
                </div>
                <div className="keyword-tags">
                    {noteMatch.map((kw, i) => (
                        <span className="keyword-tag" key={i}>
                            {kw}
                            <span className="tag-remove" onClick={() => removeListItem("备注1匹配", i)}>×</span>
                        </span>
                    ))}
                </div>
                <div className="keyword-input-row">
                    <input
                        className="form-input"
                        value={newNote}
                        onChange={e => setNewNote(e.target.value)}
                        onKeyDown={e => { if (e.key === "Enter") addListItem("备注1匹配", newNote, setNewNote); }}
                        placeholder="输入备注1匹配值，回车添加"
                    />
                    <button className="btn btn-primary btn-sm" onClick={() => addListItem("备注1匹配", newNote, setNewNote)}>
                        + 添加
                    </button>
                </div>
            </div>

            <div style={{textAlign: "center", marginBottom: 16}}>
                <button className="btn btn-primary btn-lg" onClick={handleSave}>
                    💾 保存配置
                </button>
                {saveMsg && (
                    <div style={{
                        marginTop: 8,
                        fontSize: 13,
                        color: saveMsg.startsWith("✅") ? "var(--success)" : "var(--danger)"
                    }}>
                        {saveMsg}
                    </div>
                )}
            </div>
        </div>
    );
}

// ========== 根组件 ==========
function App() {
    const [activeTab, setActiveTab] = useState("batch");
    const [version, setVersion] = useState("4.7");  // 从 bridge 动态获取，失败时显示默认值
    const [author, setAuthor] = useState("");

    useEffect(() => {
        callApi('get_version').then(v => { if (v) setVersion(v); }).catch(() => {});
        callApi('get_author').then(a => { if (a) setAuthor(a); }).catch(() => {});
    }, []);

    return (
        <>
            <div className="header">
                <h1>💳 财付通交易流水处理工具</h1>
                <span className="version">v{version || "4.7"}{author ? ` · ${author}` : ""}</span>
            </div>
            <div className="tabs">
                <div className={`tab ${activeTab === "batch" ? "active" : ""}`} onClick={() => setActiveTab("batch")}>
                    单批次清洗
                </div>
                <div className={`tab ${activeTab === "merge" ? "active" : ""}`} onClick={() => setActiveTab("merge")}>
                    多批次合并
                </div>
                <div className={`tab ${activeTab === "parking" ? "active" : ""}`} onClick={() => setActiveTab("parking")}>
                    ⚙️ 停车配置
                </div>
                <div className={`tab ${activeTab === "special" ? "active" : ""}`} onClick={() => setActiveTab("special")}>
                    💝 特殊交易
                </div>
                <div className={`tab ${activeTab === "mahjong" ? "active" : ""}`} onClick={() => setActiveTab("mahjong")}>
                    🀄 麻友配置
                </div>
                <div className={`tab ${activeTab === "timeperiod" ? "active" : ""}`} onClick={() => setActiveTab("timeperiod")}>
                    ⏰ 时段配置
                </div>
            </div>
            <div className="main">
                {activeTab === "batch" ? <BatchTab />
                 : activeTab === "merge" ? <MergeTab />
                 : activeTab === "parking" ? <ParkingConfigTab />
                 : activeTab === "special" ? <SpecialFilterConfigTab />
                 : activeTab === "mahjong" ? <MahjongConfigTab />
                 : <TimePeriodTab />}
            </div>
        </>
    );
}

// pywebview 6.x: bridge 异步注入，等待 ready 事件后再渲染
// 若 2 秒后仍未触发（浏览器开发模式），直接渲染（此时 callApi 走 mock 降级）
let _appRendered = false;  // 防止重复渲染

function renderApp() {
    if (_appRendered) return;
    _appRendered = true;
    ReactDOM.createRoot(document.getElementById("root")).render(<App />);
}

if (window.pywebview) {
    // pywebview 环境：等待 bridge 就绪
    window.addEventListener('pywebviewready', renderApp);
    // 兜底：若事件已错过（bridge 在脚本加载前就已就绪），直接渲染
    if (window.pywebview.api) {
        renderApp();
    }
} else {
    // 浏览器开发模式：直接渲染（callApi 内部会降级到 mock）
    renderApp();
}
