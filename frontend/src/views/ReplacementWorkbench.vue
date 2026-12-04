<template>
  <section class="page rw-page" data-module="replacement_workbench">
    <header class="page-head">
      <div>
        <h2>换机批次工作台</h2>
        <p class="page-desc">
          按换机批次批量移交监测设备：整组受理发号、中断与恢复、按行确认实际切换并裁决同测点同时段冲突；
          确认后生成<span class="hl">测点换机受理表</span>，位移监测据此判定每笔读数在哪台设备上有效，旧设备迟报与新设备采集分账。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="new-batch" type="button" @click="openCreate">新建换机批次</button>
        <button class="btn" data-testid="refresh-all" type="button" @click="reloadAll">刷新</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">换机批次</span><strong class="stat-value">{{ overview?.batches ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">已领受理号</span><strong class="stat-value">{{ overview?.accepted ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">已完成批次</span><strong class="stat-value">{{ overview?.completed_batches ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">有效新旧对应</span><strong class="stat-value">{{ overview?.effective_correspondences ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">待办/冲突行</span><strong class="stat-value warn">{{ overview?.pending_lines.length ?? '—' }}</strong></article>
    </div>

    <p v-if="notice" class="notice" :class="notice.kind === 'ok' ? 'notice-ok' : 'notice-err'" data-testid="notice">
      {{ notice.text }}
    </p>

    <nav class="rw-tabs" data-testid="tabs">
      <button v-for="t in tabs" :key="t.key" type="button" class="rw-tab"
              :class="{ active: tab === t.key }" :data-testid="`tab-${t.key}`" @click="switchTab(t.key)">
        {{ t.label }}
        <span v-if="t.key === 'batches' && overview?.pending_lines.length" class="tab-badge">{{ overview.pending_lines.length }}</span>
      </button>
    </nav>

    <!-- ═══════════════ 批次办理 ═══════════════ -->
    <div v-if="tab === 'batches'" class="tab-pane" data-testid="pane-batches">
      <form class="filter-bar" @submit.prevent="loadBatches">
        <label class="filter-item"><span>批次编号 / 受理号 / 测点</span>
          <input v-model="batchKeyword" data-testid="batch-keyword" placeholder="如 SW-605 / SL-20261204-605" />
        </label>
        <label class="filter-item"><span>批次状态</span>
          <select v-model="batchStatus" data-testid="batch-status">
            <option value="">全部</option>
            <option v-for="s in batchStatuses" :key="s" :value="s">{{ s }}</option>
          </select>
        </label>
        <button class="btn" data-testid="batch-query" type="submit">查询</button>
        <button class="btn ghost" type="button" @click="batchKeyword = ''; batchStatus = ''; loadBatches()">重置</button>
      </form>

      <div v-if="loadingBatches" class="empty-state">批次加载中…</div>
      <div v-else-if="!batches.length" class="empty-state">暂无换机批次，点击右上角「新建换机批次」</div>

      <article v-for="b in batches" :key="b.id" class="batch-card" :data-testid="`batch-card-${b.批次编号}`" :data-status="b.status">
        <header class="batch-head">
          <div class="batch-title-line">
            <span class="batch-code">{{ b.批次编号 }}</span>
            <span class="tag" :class="`tag-status-${b.status}`">{{ b.status }}</span>
            <span class="tag" :class="b.工作台状态 === '已中断' ? 'tag-interrupt' : 'tag-running'">{{ b.工作台状态 }}</span>
            <span class="tag tag-type">{{ b.批次类型 }}</span>
          </div>
          <div class="batch-meta">
            <span>受理号：<code>{{ b.受理号 || '未发号' }}</code></span>
            <span>测点：<strong>{{ b.测点编号 }}</strong> {{ b.测位名称 }}（{{ b.关联隐患点 }}）</span>
            <span>办理人：{{ b.办理人 || '—' }}</span>
            <span>受理：{{ b.受理时间 || '—' }}</span>
            <span v-if="b.中断时间">中断于 {{ b.中断时间 }}{{ b.中断原因 ? `（${b.中断原因}）` : '' }}</span>
            <span v-if="b.恢复时间">恢复于 {{ b.恢复时间 }}</span>
          </div>
        </header>

        <div class="table-scroll">
          <table class="data-table line-table">
            <thead>
              <tr><th>行</th><th>旧设备（原采集）</th><th></th><th>新设备（接替）</th><th>新机状态</th><th>行状态</th><th>实际生效时间</th><th>裁决/说明</th><th>续作</th></tr>
            </thead>
            <tbody>
              <tr v-for="ln in b.lines" :key="ln.line_id" :data-testid="`line-${ln.line_id}`">
                <td>{{ ln.line_no }}</td>
                <td><strong>{{ ln.旧设备编号 }}</strong><span class="dim"> {{ ln.旧设备类型 || '' }}</span></td>
                <td class="arrow">→</td>
                <td><strong>{{ ln.新设备编号 }}</strong><span class="dim"> {{ ln.新设备类型 || '' }}</span></td>
                <td><span class="tag" :class="readyTagClass(ln.新机状态)">{{ ln.新机状态 }}</span></td>
                <td><span class="tag" :class="lineStateTagClass(ln.行状态)">{{ ln.行状态 }}</span></td>
                <td>{{ ln.实际生效时间 || '—' }}</td>
                <td class="note-cell">{{ ln.结果说明 || '—' }}</td>
                <td class="row-actions">
                  <button v-if="ln.新机状态 === '复校中' || ln.行状态 === '等待复校'"
                          class="link" type="button" :data-testid="`ready-${b.批次编号}-${ln.line_id}`"
                          :disabled="busyKey === `ready-${ln.line_id}`"
                          @click="markReady(b, ln)">
                    {{ busyKey === `ready-${ln.line_id}` ? '提交中…' : '复校完成·标记就绪' }}
                  </button>
                  <span v-else-if="ln.行状态 === '已生效'" class="dim">已入受理表 #{{ ln.受理明细ID }}</span>
                  <span v-else class="dim">随批次确认</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <footer class="batch-actions">
          <button v-if="!b.受理号" class="btn primary" type="button" :data-testid="`accept-${b.批次编号}`"
                  :disabled="busyKey === `accept-${b.批次编号}`" @click="doAccept(b)">受理发号</button>
          <button v-if="b.工作台状态 !== '已中断' && b.status !== '已完成'" class="btn" type="button"
                  :data-testid="`interrupt-${b.批次编号}`" :disabled="busyKey === `interrupt-${b.批次编号}`"
                  @click="doInterrupt(b)">中断工作台</button>
          <button v-if="b.工作台状态 === '已中断'" class="btn primary" type="button"
                  :data-testid="`resume-${b.批次编号}`" :disabled="busyKey === `resume-${b.批次编号}`"
                  @click="doResume(b)">恢复办理</button>
          <button v-if="hasPendingLines(b)" class="btn primary" type="button"
                  :data-testid="`confirm-${b.批次编号}`" @click="openConfirm(b)">确认切换（冲突裁决）</button>
          <RouterLink class="link-btn" :to="`/replacement?tab=forms&point=${b.测点编号}`">查看受理表</RouterLink>
        </footer>
      </article>
    </div>

    <!-- ═══════════════ 测点换机受理表 ═══════════════ -->
    <div v-if="tab === 'forms'" class="tab-pane" data-testid="pane-forms">
      <form class="filter-bar" @submit.prevent="loadForms">
        <label class="filter-item"><span>按测点筛选受理表</span>
          <select v-model="formPoint" data-testid="form-point" @change="loadFormPreview">
            <option value="">全部测点</option>
            <option v-for="p in points" :key="p.测点编号" :value="p.测点编号">
              {{ p.测点编号 }} {{ p.测位名称 }}（{{ p.关联隐患点 }}）
            </option>
          </select>
        </label>
        <button class="btn" type="submit">刷新受理表</button>
      </form>

      <div v-if="formPreview" class="form-sheet" data-testid="form-sheet">
        <div class="form-sheet-head">
          <h3>位移监测 · 测点换机受理表</h3>
          <div class="form-sheet-meta">
            <span>测点编号：<strong>{{ formPreview.form['测点编号'] }}</strong></span>
            <span>测位名称：{{ formPreview.form['测位名称'] }}</span>
            <span>关联隐患点：{{ formPreview.form['关联隐患点'] }}</span>
          </div>
        </div>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>受理号</th><th>批次</th><th>类型</th><th>旧设备</th><th>新设备</th><th>生效起始</th><th>状态</th><th>说明</th></tr></thead>
            <tbody>
              <tr v-for="h in formPreview.form['受理记录'] as Handover[]" :key="h.id">
                <td><code>{{ h.受理号 }}</code></td><td>{{ h.批次编号 }}</td>
                <td>{{ batchTypeOf(h.批次编号) }}</td>
                <td>{{ h.旧设备编号 }}</td><td>{{ h.新设备编号 }}</td>
                <td>{{ h.生效起始时间 }}</td><td>{{ h.status }}</td><td class="note-cell">{{ h.状态说明 }}</td>
              </tr>
              <tr v-if="!(formPreview.form['受理记录'] as Handover[]).length">
                <td colspan="8" class="empty-state">该测点尚无确认生效的换机对应；批次受理后在「批次办理」中确认切换即自动生成</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <h3 class="section-title">受理表明细台账（swap_handover）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>ID</th><th>受理号</th><th>批次</th><th>测点</th><th>旧设备→新设备</th><th>生效起始</th><th>生效结束</th><th>状态</th><th>确认时间</th></tr></thead>
          <tbody>
            <tr v-for="h in forms" :key="h.id" :data-testid="`form-row-${h.id}`">
              <td>{{ h.id }}</td><td><code>{{ h.受理号 }}</code></td><td>{{ h.批次编号 }}</td>
              <td>{{ h.测点编号 }} {{ h.测位名称 }}</td>
              <td>{{ h.旧设备编号 }} → <strong>{{ h.新设备编号 }}</strong></td>
              <td>{{ h.生效起始时间 }}</td><td>{{ h.生效结束时间 || '至今' }}</td>
              <td><span class="tag" :class="h.status === '有效' ? 'tag-ok' : 'tag-muted'">{{ h.status }}</span></td>
              <td>{{ h.确认时间 || '—' }}</td>
            </tr>
            <tr v-if="!forms.length"><td colspan="9" class="empty-state">暂无受理明细</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ═══════════════ 读数归属核验与分账 ═══════════════ -->
    <div v-if="tab === 'attribution'" class="tab-pane" data-testid="pane-attribution">
      <div class="attr-grid">
        <section class="panel">
          <h3>① 读受理表判定读数设备有效性</h3>
          <p class="dim">输入测点/设备与采集时刻，系统按测点换机受理表的实际生效时段回答「本笔读数在哪台设备上有效」。</p>
          <form class="analysis-form" @submit.prevent="doResolve">
            <label>测点
              <select v-model="resolveForm.point" data-testid="resolve-point">
                <option value="">按设备定位</option>
                <option v-for="p in points" :key="p.测点编号" :value="p.测点编号">{{ p.测点编号 }} {{ p.测位名称 }}</option>
              </select>
            </label>
            <label>读数设备编号
              <input v-model="resolveForm.device" data-testid="resolve-device" placeholder="如 MD-611" />
            </label>
            <label>采集时刻
              <input v-model="resolveForm.time" data-testid="resolve-time" placeholder="2026-12-04 10:00" />
            </label>
            <button class="btn primary" data-testid="resolve-submit" type="submit">判定</button>
          </form>
          <div v-if="resolveResult" class="resolve-box" data-testid="resolve-result">
            <div class="resolve-main">
              <span class="dim">判定时刻 {{ resolveResult.判定时刻 }}</span>
              <div class="resolve-valid">有效设备：<strong data-testid="resolve-valid-device">{{ resolveResult.valid_device || '—' }}</strong></div>
              <div v-if="resolveResult.reported_device" class="resolve-check">
                上报设备 {{ resolveResult.reported_device }}：
                <span :class="resolveResult.reported_device_valid ? 'ok-text' : 'err-text'">
                  {{ resolveResult.reported_device_valid ? '与受理表一致，本笔有效' : '与受理表不一致，该时刻应记在新机上' }}
                </span>
              </div>
              <p class="basis">{{ resolveResult.basis }}</p>
              <p class="dim">入账提示：{{ resolveResult.account_hint }}</p>
              <div v-if="resolveResult.correspondence" class="corr-line">
                依据：受理号 <code>{{ resolveResult.correspondence.受理号 }}</code>
                批次 {{ resolveResult.correspondence.批次编号 }}
                {{ resolveResult.correspondence.旧设备编号 }}→{{ resolveResult.correspondence.新设备编号 }}
                （{{ resolveResult.correspondence.生效起始时间 }} 生效）
              </div>
              <div v-if="resolveResult.mappings.length" class="mapping-list" data-testid="resolve-mappings">
                <span class="dim">该测点截至判定时刻已生效的新旧对应：</span>
                <span v-for="m in resolveResult.mappings" :key="m.受理明细ID" class="corr-chip chip-ok">
                  {{ m.旧设备编号 }}→{{ m.当时有效设备 }}（{{ m.批次编号 }} @{{ m.生效起始时间 }}）
                </span>
              </div>
            </div>
          </div>
        </section>

        <section class="panel">
          <h3>② 补录交割前旧读数（按原设备、原时段）</h3>
          <form class="analysis-form supplement-form" @submit.prevent="doSupplement">
            <label>原采集设备 *
              <select v-model="supplementForm.设备编号" data-testid="supplement-device">
                <option value="">选择旧设备</option>
                <option v-for="d in deviceOptions" :key="String(d.id)" :value="String(d['设备编号'])">
                  {{ d['设备编号'] }}（{{ d['设备类型'] }} / {{ d['测点编号'] || d['关联隐患点'] }} / {{ d.status }}）
                </option>
              </select>
            </label>
            <label>原采集时间 *
              <input v-model="supplementForm.采集时间" data-testid="supplement-time" placeholder="2026-12-04 08:30" />
            </label>
            <label>水平位移<input v-model="supplementForm.水平位移" data-testid="supplement-h" placeholder="6.8mm/d" /></label>
            <label>垂直位移<input v-model="supplementForm.垂直位移" data-testid="supplement-v" placeholder="-2.1mm/d" /></label>
            <label>方向角<input v-model="supplementForm.方向角" data-testid="supplement-dir" placeholder="N52°E" /></label>
            <label>数据质量<input v-model="supplementForm.数据质量" data-testid="supplement-quality" placeholder="优良" /></label>
            <label class="wide">备注<input v-model="supplementForm.备注说明" data-testid="supplement-remark" placeholder="补到的旧读数来源/说明" /></label>
            <button class="btn primary" data-testid="supplement-submit" type="submit">补录并入旧设备迟报账</button>
          </form>
          <p v-if="supplementResult" class="notice notice-ok" data-testid="supplement-result">{{ supplementResult.message }}</p>
        </section>
      </div>

      <section class="panel">
        <h3>③ 设备/位移分账台账</h3>
        <form class="filter-bar" @submit.prevent="loadLedger">
          <label class="filter-item"><span>测点</span>
            <select v-model="ledgerPoint" data-testid="ledger-point" @change="loadLedger">
              <option v-for="p in points" :key="p.测点编号" :value="p.测点编号">{{ p.测点编号 }} {{ p.测位名称 }}</option>
            </select>
          </label>
          <button class="btn" type="submit">刷新账册</button>
        </form>
        <div v-if="ledger" class="account-grid">
          <article class="account account-old-late" data-testid="account-old-late">
            <h4>{{ ledger.accounts.old_device_late.账册名称 }} <span class="count">{{ ledger.accounts.old_device_late.count }} 笔</span></h4>
            <p class="dim">{{ ledger.accounts.old_device_late.说明 }}</p>
            <div class="table-scroll">
              <table class="data-table">
                <thead><tr><th>采集时间/补录时间</th><th>原设备</th><th>水平</th><th>垂直</th><th>有效设备(受理表)</th><th>备注</th></tr></thead>
                <tbody>
                  <tr v-for="it in ledger.accounts.old_device_late.items" :key="it.id">
                    <td>{{ it.采集时间 }}<br /><span class="dim">补 {{ it.补录时间 || '—' }}</span></td>
                    <td><strong>{{ it.关联设备 }}</strong></td>
                    <td>{{ it.水平位移 }}</td><td>{{ it.垂直位移 }}</td>
                    <td>{{ it.有效性判定?.valid_device || '—' }}</td>
                    <td class="note-cell">{{ it.备注说明 }}</td>
                  </tr>
                  <tr v-if="!ledger.accounts.old_device_late.items.length"><td colspan="6" class="empty-state">暂无旧设备迟报</td></tr>
                </tbody>
              </table>
            </div>
          </article>
          <article class="account account-new" data-testid="account-new">
            <h4>{{ ledger.accounts.new_device_collection.账册名称 }} <span class="count">{{ ledger.accounts.new_device_collection.count }} 笔</span></h4>
            <p class="dim">{{ ledger.accounts.new_device_collection.说明 }}</p>
            <div class="table-scroll">
              <table class="data-table">
                <thead><tr><th>采集时间</th><th>新设备</th><th>水平</th><th>垂直</th><th>合位移</th><th>备注</th></tr></thead>
                <tbody>
                  <tr v-for="it in ledger.accounts.new_device_collection.items" :key="it.id">
                    <td>{{ it.采集时间 }}</td><td><strong>{{ it.关联设备 }}</strong></td>
                    <td>{{ it.水平位移 }}</td><td>{{ it.垂直位移 }}</td><td>{{ it.合位移 }}</td>
                    <td class="note-cell">{{ it.备注说明 }}</td>
                  </tr>
                  <tr v-if="!ledger.accounts.new_device_collection.items.length"><td colspan="6" class="empty-state">暂无新设备采集</td></tr>
                </tbody>
              </table>
            </div>
          </article>
        </div>
        <details v-if="ledger" class="sub-ledger">
          <summary>换机前旧设备常规账（{{ ledger.accounts.old_device_normal.count }} 笔）与归属异常待核（{{ ledger.accounts.mismatched.count }} 笔）</summary>
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>账别</th><th>采集时间</th><th>设备</th><th>类别</th><th>位移</th><th>说明</th></tr></thead>
              <tbody>
                <tr v-for="it in ledger.accounts.old_device_normal.items" :key="`n-${it.id}`">
                  <td>旧机常规</td><td>{{ it.采集时间 }}</td><td>{{ it.关联设备 }}</td><td>{{ it.入账类别 }}</td>
                  <td>{{ it.合位移 || it.水平位移 }}</td><td class="note-cell">{{ it.备注说明 }}</td>
                </tr>
                <tr v-for="it in ledger.accounts.mismatched.items" :key="`m-${it.id}`" class="mismatch-row">
                  <td>归属异常</td><td>{{ it.采集时间 }}</td><td>{{ it.关联设备 }}</td><td>{{ it.入账类别 }}</td>
                  <td>{{ it.合位移 || it.水平位移 }}</td><td class="err-text">{{ it.异常说明 }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </details>
      </section>
    </div>

    <!-- ═══════════════ 测点详情（设备/位移按测点关联 + 资料回查） ═══════════════ -->
    <div v-if="tab === 'point'" class="tab-pane" data-testid="pane-point">
      <form class="filter-bar" @submit.prevent="loadPointDetail">
        <label class="filter-item"><span>选择测点</span>
          <select v-model="pointRef" data-testid="point-select">
            <option v-for="p in points" :key="p.测点编号" :value="p.测点编号">{{ p.测点编号 }} {{ p.测位名称 }}（{{ p.关联隐患点 }}）</option>
          </select>
        </label>
        <button class="btn" type="submit">查看测点详情</button>
      </form>

      <div v-if="pointDetail" class="point-detail" data-testid="point-detail">
        <section class="panel">
          <h3>{{ pointDetail.point['测点编号'] }} · {{ pointDetail.point['测位名称'] }}</h3>
          <dl class="detail-grid">
            <div><dt>关联隐患点</dt><dd>{{ pointDetail.point['关联隐患点'] }}</dd></div>
            <div><dt>监测类型</dt><dd>{{ pointDetail.point['监测类型'] || '位移监测' }}</dd></div>
            <div><dt>状态</dt><dd>{{ pointDetail.point.status }}</dd></div>
            <div><dt>负责人</dt><dd>{{ pointDetail.point['负责人'] || '—' }}</dd></div>
            <div><dt>启用日期</dt><dd>{{ pointDetail.point['启用日期'] || '—' }}</dd></div>
            <div><dt>位置描述</dt><dd>{{ pointDetail.point['位置描述'] || '—' }}</dd></div>
            <div class="wide"><dt>备注</dt><dd>{{ pointDetail.point['备注说明'] || '—' }}</dd></div>
          </dl>
        </section>

        <section class="panel">
          <h3>设备档案（{{ pointDetail.devices.length }} 台，含已移交停用旧机，可回查原测位资料）</h3>
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>设备编号</th><th>类型</th><th>状态</th><th>校准状态/日期</th><th>安装位置</th><th>备注</th></tr></thead>
              <tbody>
                <tr v-for="d in pointDetail.devices" :key="String(d.id)" :data-testid="`point-device-${d['设备编号']}`">
                  <td><strong>{{ d['设备编号'] }}</strong></td><td>{{ d['设备类型'] }}</td>
                  <td><span class="tag" :class="d.status === '已停用' ? 'tag-stopped' : 'tag-ok'">{{ d.status }}</span></td>
                  <td>{{ d['校准状态'] || '—' }} / {{ d['校准日期'] || '未校准' }}</td>
                  <td>{{ d['安装位置'] }}</td><td class="note-cell">{{ d['备注说明'] }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section class="panel">
          <h3>换机批次与受理对应</h3>
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>批次</th><th>受理号</th><th>类型</th><th>状态/工作台</th><th>新旧对应（实际生效）</th></tr></thead>
              <tbody>
                <tr v-for="b in pointDetail.batches" :key="b.id">
                  <td><RouterLink :to="`/replacement?tab=batches`" class="link">{{ b.批次编号 }}</RouterLink></td>
                  <td><code>{{ b.受理号 || '未发号' }}</code></td><td>{{ b.批次类型 }}</td>
                  <td>{{ b.status }} / {{ b.工作台状态 }}</td>
                  <td>
                    <span v-for="ln in b.lines" :key="ln.line_id" class="corr-chip"
                          :class="ln.行状态 === '已生效' ? 'chip-ok' : ln.行状态 === '冲突未办' ? 'chip-conflict' : 'chip-wait'">
                      {{ ln.旧设备编号 }}→{{ ln.新设备编号 }}：{{ ln.行状态 }}<template v-if="ln.实际生效时间">@{{ ln.实际生效时间 }}</template>
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section class="panel">
          <h3>位移读数（{{ pointDetail.readings.length }} 笔，按测点关联）</h3>
          <div class="table-scroll">
            <table class="data-table">
              <thead><tr><th>采集时间</th><th>采集设备</th><th>入账类别</th><th>水平/垂直</th><th>合位移</th><th>质量</th><th>备注</th></tr></thead>
              <tbody>
                <tr v-for="r in pointDetail.readings" :key="r.id">
                  <td>{{ r.采集时间 }}<span v-if="r.补录时间" class="dim">（补 {{ r.补录时间 }}）</span></td>
                  <td><strong>{{ r.关联设备 }}</strong></td><td>{{ r.入账类别 || '—' }}</td>
                  <td>{{ r.水平位移 }} / {{ r.垂直位移 }}</td><td>{{ r.合位移 }}</td><td>{{ r.数据质量 }}</td>
                  <td class="note-cell">{{ r.备注说明 }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section class="panel">
          <h3>测位办理时间线（原测位资料回查）</h3>
          <ol class="timeline-list">
            <li v-for="(e, i) in pointDetail.timeline" :key="i">
              <span class="tl-time">{{ e.time || '—' }}</span>
              <span class="tag tag-type">{{ e.type }}</span>
              <span class="tl-text">{{ e.text }}</span>
            </li>
          </ol>
        </section>
      </div>
    </div>

    <!-- ═══════════════ 新建批次弹窗 ═══════════════ -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal modal-wide" @submit.prevent="submitCreate">
        <h3>新建换机批次（按批次批量移交）</h3>
        <p class="dim">同一测点的批次重投请填写已有批次编号，系统幂等回查、不会新建移交。</p>
        <div class="create-grid">
          <label class="create-field"><span>批次编号（留空自动生成 SW-6xx）</span>
            <input v-model="createForm.批次编号" data-testid="create-code" placeholder="如 SW-607" />
          </label>
          <label class="create-field"><span>批次类型</span>
            <select v-model="createForm.批次类型" data-testid="create-type">
              <option>整组换机</option><option>单台换机</option><option>批次移交</option>
            </select>
          </label>
          <label class="create-field"><span>关联隐患点</span>
            <select v-model="createForm.关联隐患点" data-testid="create-hp">
              <option value="">请选择隐患点</option>
              <option v-for="h in hazardOptions" :key="String(h.id)" :value="String(h['隐患点编号'])">{{ h['隐患点编号'] }} {{ h['灾害类型'] }}</option>
            </select>
          </label>
          <label class="create-field"><span>测点（同名测位必须选编号）*</span>
            <select v-model="createForm.测点编号" data-testid="create-point">
              <option value="">请选择测点</option>
              <option v-for="p in createPointOptions" :key="p.测点编号" :value="p.测点编号">
                {{ p.测点编号 }} · {{ p.测位名称 }}（{{ p.关联隐患点 }}）
              </option>
            </select>
          </label>
          <label class="create-field"><span>办理人</span><input v-model="createForm.办理人" data-testid="create-operator" /></label>
          <label class="create-field"><span>计划生效时间</span><input v-model="createForm.计划生效时间" data-testid="create-plan-time" placeholder="2026-12-04 14:00" /></label>
          <label class="create-field wide"><span>备注说明</span><input v-model="createForm.备注说明" data-testid="create-remark" /></label>
        </div>
        <p v-if="createPointAmbiguous" class="warn-text" data-testid="create-ambiguous">
          注意：所选测位名称在多个隐患点存在同名测位，请确认测点编号与隐患点一致。
        </p>

        <h4 class="items-title">设备新旧对应（每行一台）</h4>
        <div v-for="(item, idx) in createItems" :key="idx" class="item-row">
          <span class="item-index">{{ idx + 1 }}</span>
          <label class="create-field item-old"><span>旧设备 *</span>
            <select v-model="item.旧设备编号" :data-testid="`create-old-${idx}`">
              <option value="">选择旧设备</option>
              <option v-for="d in deviceOptions" :key="String(d.id)" :value="String(d['设备编号'])">
                {{ d['设备编号'] }}（{{ d['设备类型'] }} / {{ d['测点编号'] || d['关联隐患点'] }} / {{ d.status }}）
              </option>
            </select>
          </label>
          <span class="item-arrow">→</span>
          <label class="create-field item-new"><span>新设备（留空自动建档）</span>
            <select v-model="item.新设备编号" :data-testid="`create-new-${idx}`">
              <option value="">自动建档新仪器</option>
              <option v-for="d in newDeviceOptions" :key="String(d.id)" :value="String(d['设备编号'])">
                {{ d['设备编号'] }}（{{ d['设备类型'] }} / {{ d['校准状态'] || d.status }}）
              </option>
            </select>
          </label>
          <label class="create-field item-state"><span>新机状态</span>
            <select v-model="item.新机状态" :data-testid="`create-state-${idx}`">
              <option>已到场</option><option>复校完成</option><option>复校中</option><option>未到货</option>
            </select>
          </label>
          <button class="btn ghost item-remove" type="button" :disabled="createItems.length === 1"
                  :data-testid="`remove-item-${idx}`" @click="createItems.splice(idx, 1)">删除</button>
        </div>
        <button class="btn" type="button" data-testid="add-item" @click="addItem">+ 增加一台设备</button>

        <p v-if="createError" class="error-text" data-testid="create-error">{{ createError }}</p>
        <div class="page-actions modal-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="create-submit" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '建批并受理发号' }}
          </button>
        </div>
      </form>
    </div>

    <!-- ═══════════════ 确认切换弹窗（冲突裁决结果） ═══════════════ -->
    <div v-if="confirmTarget" class="modal-backdrop" data-testid="confirm-modal">
      <form class="modal" @submit.prevent="submitConfirm">
        <h3>确认切换 · {{ confirmTarget.批次编号 }}（{{ confirmTarget.测点编号 }}）</h3>
        <label class="create-field"><span>实际生效时间</span>
          <input v-model="confirmTime" type="datetime-local" data-testid="confirm-time" />
        </label>
        <div class="confirm-lines">
          <label v-for="ln in confirmTarget.lines" :key="ln.line_id" class="confirm-line">
            <input type="checkbox" :value="ln.line_id" v-model="confirmChecked[ln.line_id]"
                   :disabled="ln.行状态 === '已生效'" :data-testid="`confirm-check-${ln.line_id}`" />
            <span>{{ ln.line_id }}：{{ ln.旧设备编号 }}→{{ ln.新设备编号 }}
              （{{ ln.新机状态 }} / 当前{{ ln.行状态 }}）</span>
          </label>
        </div>
        <label class="create-field"><span>备注</span><input v-model="confirmRemark" data-testid="confirm-remark" /></label>

        <div v-if="confirmResult" class="confirm-result" data-testid="confirm-result">
          <p class="confirm-message" :class="confirmResult.ok ? 'ok-text' : 'err-text'">{{ confirmResult.message }}</p>
          <ul class="result-list">
            <li v-for="r in confirmResult.results" :key="r.line_id" :class="`outcome-${r.outcome}`">
              <strong>[{{ outcomeLabel(r.outcome) }}]</strong> {{ r.message }}
              <div v-if="r.winner" class="winner-box">
                在先实际办成：{{ r.winner.旧设备编号 }}→{{ r.winner.新设备编号 }}
                （{{ r.winner.批次编号 }} / {{ r.winner.受理号 }} / {{ r.winner.生效起始时间 }}）
              </div>
            </li>
          </ul>
        </div>
        <p v-else-if="confirmError" class="error-text" data-testid="confirm-error">{{ confirmError }}</p>

        <div class="page-actions modal-actions">
          <button class="btn" type="button" data-testid="confirm-close" @click="closeConfirm">关闭</button>
          <button class="btn primary" data-testid="confirm-submit" type="submit" :disabled="confirming">
            {{ confirming ? '裁决中…' : '提交确认（按实际时段裁决）' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { listEntries } from '@/api/backend-service'
import {
  replacementApi,
  type ConfirmResult,
  type Handover,
  type LedgerResult,
  type MeasurePoint,
  type OverviewResult,
  type PointDetail,
  type ReplacementBatch,
  type ResolveResult,
} from '@/api/replacement'
import type { EntryRow } from '@/data/types'

type TabKey = 'batches' | 'forms' | 'attribution' | 'point'
const tabs: Array<{ key: TabKey; label: string }> = [
  { key: 'batches', label: '换机批次办理' },
  { key: 'forms', label: '测点换机受理表' },
  { key: 'attribution', label: '读数归属与分账' },
  { key: 'point', label: '测点详情回查' },
]
const batchStatuses = ['待受理', '已受理', '已中断', '部分移交', '已完成']

const route = useRoute()
const router = useRouter()
const tab = ref<TabKey>((route.query.tab as TabKey) || 'batches')

const notice = ref<{ kind: 'ok' | 'error'; text: string } | null>(null)
const busyKey = ref('')
function showNotice(kind: 'ok' | 'error', text: string) {
  notice.value = { kind, text }
}

const overview = ref<OverviewResult | null>(null)
const points = ref<MeasurePoint[]>([])
const deviceOptions = ref<EntryRow[]>([])
const hazardOptions = ref<EntryRow[]>([])

const batches = ref<ReplacementBatch[]>([])
const batchKeyword = ref('')
const batchStatus = ref('')
const loadingBatches = ref(false)

const forms = ref<Handover[]>([])
const formPoint = ref('CD-601')
const formPreview = ref<{ ok: boolean; form: Record<string, unknown> } | null>(null)

const resolveForm = ref({ point: 'CD-601', device: 'MD-611', time: '2026-12-04 10:00' })
const resolveResult = ref<ResolveResult | null>(null)
const supplementForm = ref<Record<string, string>>({
  设备编号: '', 采集时间: '2026-12-04 08:30', 水平位移: '', 垂直位移: '', 方向角: '', 数据质量: '优良', 备注说明: '',
})
const supplementResult = ref<{ message: string } | null>(null)
const ledgerPoint = ref('CD-601')
const ledger = ref<LedgerResult | null>(null)

const pointRef = ref('CD-601')
const pointDetail = ref<PointDetail | null>(null)

// 新建批次
const showCreate = ref(false)
const creating = ref(false)
const createError = ref('')
const createForm = ref({
  批次编号: '', 批次类型: '整组换机', 关联隐患点: '', 测点编号: '', 办理人: '陈工',
  计划生效时间: '', 备注说明: '',
})
const createItems = ref<Array<{ 旧设备编号: string; 新设备编号: string; 新机状态: string }>>([
  { 旧设备编号: '', 新设备编号: '', 新机状态: '已到场' },
])

// 确认弹窗
const confirmTarget = ref<ReplacementBatch | null>(null)
const confirmTime = ref('')
const confirmChecked = ref<Record<string, boolean>>({})
const confirmRemark = ref('')
const confirmResult = ref<ConfirmResult | null>(null)
const confirmError = ref('')
const confirming = ref(false)

const createPointOptions = computed(() =>
  createForm.value.关联隐患点
    ? points.value.filter((p) => p.关联隐患点 === createForm.value.关联隐患点)
    : points.value,
)
const createPointAmbiguous = computed(() => {
  const p = points.value.find((x) => x.测点编号 === createForm.value.测点编号)
  return !!p && points.value.some((x) => x.测位名称 === p.测位名称 && x.测点编号 !== p.测点编号)
})
const newDeviceOptions = computed(() =>
  deviceOptions.value.filter((d) => {
    const code = String(d['设备编号'] ?? '')
    return code.startsWith('MD-6') || String(d.status) === '待安装'
  }),
)

function hasPendingLines(b: ReplacementBatch): boolean {
  return b.lines.some((ln) => ln.行状态 !== '已生效')
}

function readyTagClass(state: string): string {
  if (state === '复校中') return 'tag-wait'
  if (state === '未到货') return 'tag-stopped'
  return 'tag-ok'
}
function lineStateTagClass(state: string): string {
  if (state === '已生效') return 'tag-ok'
  if (state === '冲突未办') return 'tag-conflict'
  if (state === '等待复校') return 'tag-wait'
  return 'tag-muted'
}
function outcomeLabel(o: string): string {
  return { success: '办成', waiting: '等待', conflict: '冲突', already_effective: '已生效' }[o] || o
}
function batchTypeOf(code: string): string {
  return batches.value.find((b) => b.批次编号 === code)?.批次类型 || '—'
}

function switchTab(key: TabKey) {
  tab.value = key
  router.replace({ query: { ...route.query, tab: key } })
  if (key === 'forms') loadForms()
  if (key === 'attribution') loadLedger()
  if (key === 'point') loadPointDetail()
}

// 来自页面内 RouterLink / 侧边导航的同路由 query 变化（组件被复用）时同步页签
watch(
  () => [route.query.tab, route.query.point] as const,
  ([queryTab, queryPoint]) => {
    const key = (queryTab as TabKey | undefined) ?? 'batches'
    const point = typeof queryPoint === 'string' ? queryPoint : ''
    if (key !== tab.value) {
      tab.value = key
      if (key === 'forms') {
        if (point) formPoint.value = point
        void loadForms()
      } else if (key === 'attribution') {
        if (point) ledgerPoint.value = point
        void loadLedger()
      } else if (key === 'point') {
        if (point) pointRef.value = point
        void loadPointDetail()
      } else {
        void loadBatches()
      }
    } else if (key === 'forms' && point) {
      formPoint.value = point
      void loadForms()
    }
  },
)

async function reloadAll() {
  await Promise.all([loadOverview(), loadPoints(), loadBatches(), loadForms()])
  await Promise.all([loadLedger(), loadPointDetail()])
}

async function loadOverview() {
  try {
    overview.value = await replacementApi.overview()
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '总览加载失败')
  }
}
async function loadPoints() {
  try {
    const res = await replacementApi.listPoints()
    points.value = res.items
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '测点加载失败')
  }
}
async function loadBaseOptions() {
  try {
    const [devs, hps] = await Promise.all([
      listEntries('monitor_device'),
      listEntries('hazard_point'),
    ])
    deviceOptions.value = devs.items
    hazardOptions.value = hps.items
  } catch {
    /* 选项加载失败不阻塞主流程 */
  }
}

async function loadBatches() {
  loadingBatches.value = true
  try {
    const params: Record<string, string> = {}
    if (batchKeyword.value.trim()) params.keyword = batchKeyword.value.trim()
    if (batchStatus.value) params.status = batchStatus.value
    const res = await replacementApi.listBatches(params)
    batches.value = res.items
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '批次加载失败')
  } finally {
    loadingBatches.value = false
  }
}

async function loadForms() {
  try {
    const params: Record<string, string> = {}
    if (formPoint.value) params.point = formPoint.value
    const res = await replacementApi.listForms(params)
    forms.value = res.items
    await loadFormPreview()
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '受理表加载失败')
  }
}
async function loadFormPreview() {
  if (!formPoint.value) {
    formPreview.value = null
    return
  }
  try {
    formPreview.value = await replacementApi.pointForm(formPoint.value)
  } catch {
    formPreview.value = null
  }
}

async function loadLedger() {
  if (!ledgerPoint.value) return
  try {
    ledger.value = await replacementApi.ledger(ledgerPoint.value)
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '账册加载失败')
  }
}
async function loadPointDetail() {
  if (!pointRef.value) return
  try {
    pointDetail.value = await replacementApi.pointDetail(pointRef.value)
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '测点详情加载失败')
  }
}

function openCreate() {
  createError.value = ''
  createForm.value = {
    批次编号: '', 批次类型: '整组换机', 关联隐患点: '', 测点编号: '', 办理人: '陈工',
    计划生效时间: '', 备注说明: '',
  }
  createItems.value = [{ 旧设备编号: '', 新设备编号: '', 新机状态: '已到场' }]
  showCreate.value = true
}
function addItem() {
  createItems.value.push({ 旧设备编号: '', 新设备编号: '', 新机状态: '已到场' })
}

async function submitCreate() {
  createError.value = ''
  const items = createItems.value
    .filter((it) => it.旧设备编号.trim())
    .map((it) => ({
      旧设备编号: it.旧设备编号.trim(),
      新设备编号: it.新设备编号.trim() || undefined,
      新机状态: it.新机状态,
      计划生效时间: createForm.value.计划生效时间.trim() || undefined,
    }))
  if (!createForm.value.测点编号) {
    createError.value = '请选择目标测点（同名测位必须按测点编号区分）'
    return
  }
  if (!items.length) {
    createError.value = '请至少填写一行旧设备'
    return
  }
  creating.value = true
  try {
    const res = await replacementApi.createBatch({
      批次编号: createForm.value.批次编号.trim() || undefined,
      批次类型: createForm.value.批次类型,
      测点编号: createForm.value.测点编号,
      关联隐患点: createForm.value.关联隐患点 || undefined,
      办理人: createForm.value.办理人.trim() || undefined,
      计划生效时间: createForm.value.计划生效时间.trim() || undefined,
      备注说明: createForm.value.备注说明.trim() || undefined,
      auto_accept: true,
      items,
    })
    if (!res.ok) {
      createError.value = res.message || '建批失败'
      return
    }
    showCreate.value = false
    showNotice('ok', res.message || '批次已创建并受理')
    await reloadAll()
    tab.value = 'batches'
  } catch (e) {
    createError.value = e instanceof Error ? e.message : '建批失败'
  } finally {
    creating.value = false
  }
}

async function doAccept(b: ReplacementBatch) {
  busyKey.value = `accept-${b.批次编号}`
  try {
    const res = await replacementApi.accept(b.批次编号)
    showNotice(res.ok ? 'ok' : 'error', res.message)
    await reloadAll()
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '受理失败')
  } finally {
    busyKey.value = ''
  }
}
async function doInterrupt(b: ReplacementBatch) {
  busyKey.value = `interrupt-${b.批次编号}`
  try {
    const res = await replacementApi.interrupt(b.批次编号, '工作台办理中断')
    showNotice(res.ok ? 'ok' : 'error', res.message)
    await reloadAll()
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '中断失败')
  } finally {
    busyKey.value = ''
  }
}
async function doResume(b: ReplacementBatch) {
  busyKey.value = `resume-${b.批次编号}`
  try {
    const res = await replacementApi.resume(b.批次编号)
    showNotice(res.ok ? 'ok' : 'error', res.message)
    await reloadAll()
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '恢复失败')
  } finally {
    busyKey.value = ''
  }
}
async function markReady(b: ReplacementBatch, ln: { line_id: string }) {
  busyKey.value = `ready-${ln.line_id}`
  try {
    const res = await replacementApi.markReady(b.批次编号, ln.line_id, true, '现场复校完成')
    showNotice(res.ok ? 'ok' : 'error', res.message)
    await reloadAll()
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '标记失败')
  } finally {
    busyKey.value = ''
  }
}

function nowLocalInput(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}
function openConfirm(b: ReplacementBatch) {
  confirmTarget.value = b
  confirmTime.value = nowLocalInput()
  confirmRemark.value = ''
  confirmResult.value = null
  confirmError.value = ''
  confirmChecked.value = {}
  for (const ln of b.lines) {
    confirmChecked.value[ln.line_id] = ln.行状态 !== '已生效'
  }
}
function closeConfirm() {
  confirmTarget.value = null
  confirmResult.value = null
  confirmError.value = ''
}
async function submitConfirm() {
  if (!confirmTarget.value) return
  confirming.value = true
  confirmError.value = ''
  try {
    const lineIds = confirmTarget.value.lines
      .filter((ln) => confirmChecked.value[ln.line_id])
      .map((ln) => ln.line_id)
    const res = await replacementApi.confirm(confirmTarget.value.批次编号, {
      effective_time: confirmTime.value ? confirmTime.value.replace('T', ' ') : undefined,
      line_ids: lineIds.length ? lineIds : undefined,
      remark: confirmRemark.value || undefined,
    })
    if (!res.ok) {
      confirmError.value = res.message || '确认失败'
      return
    }
    confirmResult.value = res
    showNotice('ok', res.message)
    await reloadAll()
    confirmTarget.value = batches.value.find((b) => b.批次编号 === confirmTarget.value?.批次编号) || confirmTarget.value
  } catch (e) {
    confirmError.value = e instanceof Error ? e.message : '确认失败'
  } finally {
    confirming.value = false
  }
}

async function doResolve() {
  try {
    const params: Record<string, string> = {}
    if (resolveForm.value.point) params.point = resolveForm.value.point
    if (resolveForm.value.device.trim()) params.device = resolveForm.value.device.trim()
    if (resolveForm.value.time.trim()) params.time = resolveForm.value.time.trim()
    if (!params.point && !params.device) {
      showNotice('error', '请至少选择测点或填写读数设备编号')
      return
    }
    resolveResult.value = await replacementApi.resolve(params)
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '判定失败')
  }
}

async function doSupplement() {
  supplementResult.value = null
  try {
    const res = await replacementApi.supplement({ ...supplementForm.value })
    if (!res.ok) {
      showNotice('error', res.message || '补录失败')
      return
    }
    supplementResult.value = { message: res.message }
    showNotice('ok', res.message)
    supplementForm.value = {
      设备编号: '', 采集时间: '', 水平位移: '', 垂直位移: '', 方向角: '', 数据质量: '优良', 备注说明: '',
    }
    await loadLedger()
    await loadBatches()
  } catch (e) {
    showNotice('error', e instanceof Error ? e.message : '补录失败')
  }
}

onMounted(async () => {
  await loadBaseOptions()
  await Promise.all([loadOverview(), loadPoints(), loadBatches()])
  if (route.query.tab === 'forms') await loadForms()
  if (route.query.tab === 'attribution') await loadLedger()
  if (route.query.tab === 'point') await loadPointDetail()
})
</script>

<style scoped>
.rw-page { max-width: 1480px; }
.hl { color: #175849; font-weight: 700; }
.notice { padding: 10px 14px; border-radius: 8px; font-size: 13px; margin: 10px 0; border: 1px solid transparent; }
.notice-ok { background: #e8f5ec; border-color: #b7dfc2; color: #166534; }
.notice-err { background: #fdeceb; border-color: #f3c2bd; color: #b42318; }
.warn-text { color: #9a5b00; font-size: 12px; margin: 6px 0; }
.dim { color: var(--muted); font-size: 12px; }
.ok-text { color: #15803d; font-weight: 600; }
.err-text { color: #b42318; font-weight: 600; }
.warn { color: #b45309; }
.rw-tabs { display: flex; gap: 6px; flex-wrap: wrap; margin: 14px 0; border-bottom: 2px solid var(--border); }
.rw-tab { border: 1px solid var(--border); border-bottom: none; background: #fff; border-radius: 8px 8px 0 0; padding: 10px 16px; cursor: pointer; font-size: 14px; color: #344e40; position: relative; }
.rw-tab.active { background: #173c32; color: #fff; border-color: #173c32; font-weight: 700; }
.tab-badge { display: inline-block; min-width: 18px; padding: 0 5px; margin-left: 6px; border-radius: 9px; background: #d97706; color: #fff; font-size: 11px; line-height: 18px; }
.tab-pane { animation: fade .15s ease; }
@keyframes fade { from { opacity: .4; } to { opacity: 1; } }
.batch-card { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; box-shadow: 0 1px 2px rgb(16 24 40 / 4%); }
.batch-head { margin-bottom: 10px; }
.batch-title-line { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.batch-code { font: 700 17px/1.4 "IBM Plex Mono", monospace; color: #173c32; }
.batch-meta { display: flex; flex-wrap: wrap; gap: 6px 18px; margin-top: 6px; font-size: 12.5px; color: #475569; }
.batch-meta code { background: #eef3ef; padding: 1px 6px; border-radius: 4px; }
.tag { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px; white-space: nowrap; border: 1px solid transparent; }
.tag-status-已受理, .tag-running { background: #e0edff; color: #1d4ed8; border-color: #bfd6ff; }
.tag-status-已中断, .tag-interrupt { background: #fef3c7; color: #92400e; border-color: #fde68a; }
.tag-status-部分移交 { background: #ffedd5; color: #c2410c; border-color: #fed7aa; }
.tag-status-已完成, .tag-ok { background: #dcfce7; color: #166534; border-color: #bbf7d0; }
.tag-status-待受理, .tag-muted { background: #eef2f7; color: #475569; border-color: #dbe3ec; }
.tag-type { background: #e6ede7; color: #344e40; }
.tag-wait { background: #fef3c7; color: #92400e; border-color: #fde68a; }
.tag-conflict { background: #fee2e2; color: #991b1b; border-color: #fecaca; }
.tag-stopped { background: #e5e7eb; color: #374151; border-color: #d1d5db; }
.line-table .arrow { text-align: center; color: #175849; font-weight: 700; width: 2.2em; }
.note-cell { min-width: 220px; max-width: 360px; font-size: 12px; color: #475569; }
.batch-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-top: 12px; }
.link-btn { font-size: 13px; color: var(--brand, #1f6feb); text-decoration: none; margin-left: auto; }
.section-title { margin: 22px 0 10px; font-size: 17px; }
.form-sheet { background: #fff; border: 2px solid #173c32; border-radius: 10px; padding: 18px; margin-bottom: 20px; }
.form-sheet-head { text-align: center; margin-bottom: 12px; }
.form-sheet-head h3 { margin: 0 0 8px; font-size: 20px; letter-spacing: .08em; }
.form-sheet-meta { display: flex; justify-content: center; gap: 22px; flex-wrap: wrap; font-size: 13px; }
.attr-grid { display: grid; grid-template-columns: 1.1fr .9fr; gap: 14px; }
@media (max-width: 1100px) { .attr-grid { grid-template-columns: 1fr; } }
.panel { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 16px; margin-bottom: 16px; }
.panel h3 { margin: 0 0 8px; font-size: 16px; }
.analysis-form { background: #f8faf8; border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin: 10px 0; display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; }
.analysis-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.analysis-form input, .analysis-form select { padding: 7px 9px; border: 1px solid #9eafa4; border-radius: 6px; font: inherit; min-width: 130px; }
.analysis-form label.wide { flex: 1 1 100%; }
.supplement-form label { min-width: 150px; }
.resolve-box { border: 1px solid #b7dfc2; background: #f4faf6; border-radius: 8px; padding: 14px; margin-top: 10px; }
.resolve-valid { font-size: 16px; margin: 6px 0; }
.resolve-valid strong { font: 700 22px/1.3 "IBM Plex Mono", monospace; color: #166534; }
.resolve-check { font-size: 13px; margin: 4px 0; }
.basis { font-size: 13px; line-height: 1.7; margin: 8px 0; }
.corr-line { font-size: 12.5px; color: #344e40; background: #fff; border-radius: 6px; padding: 8px 10px; border: 1px dashed var(--border); }
.corr-line code { background: #eef3ef; padding: 1px 5px; border-radius: 4px; }
.mapping-list { margin-top: 8px; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.account-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
@media (max-width: 1100px) { .account-grid { grid-template-columns: 1fr; } }
.account { border: 1px solid var(--border); border-radius: 10px; padding: 12px; background: #fff; }
.account-old-late { border-top: 3px solid #b45309; }
.account-new { border-top: 3px solid #15803d; }
.account h4 { margin: 0 0 4px; font-size: 15px; }
.account .count { font-size: 12px; color: var(--muted); font-weight: 400; }
.sub-ledger { margin-top: 12px; background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; font-size: 13px; }
.sub-ledger summary { cursor: pointer; font-weight: 600; padding: 4px 0; }
.mismatch-row { background: #fef2f2; }
.detail-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px 18px; margin: 0; }
.detail-grid dt { font-size: 12px; color: var(--muted); }
.detail-grid dd { margin: 2px 0 0; font-size: 13.5px; }
.detail-grid .wide { grid-column: 1 / -1; }
.corr-chip { display: inline-block; margin: 2px 6px 2px 0; padding: 2px 8px; border-radius: 6px; font-size: 12px; }
.chip-ok { background: #dcfce7; color: #166534; }
.chip-conflict { background: #fee2e2; color: #991b1b; }
.chip-wait { background: #fef3c7; color: #92400e; }
.timeline-list { list-style: none; margin: 0; padding: 0; }
.timeline-list li { display: flex; gap: 12px; align-items: baseline; padding: 8px 0; border-bottom: 1px dashed var(--border); font-size: 13px; flex-wrap: wrap; }
.tl-time { font-family: "IBM Plex Mono", monospace; color: var(--muted); min-width: 120px; }
.tl-text { flex: 1; min-width: 260px; line-height: 1.6; }
.modal-wide { width: min(960px, 100%); }
.create-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 0 14px; }
.modal .create-field input, .modal .create-field select { width: 100%; }
.items-title { margin: 14px 0 8px; font-size: 14px; }
.item-row { display: grid; grid-template-columns: 28px 1fr 24px 1fr 150px auto; gap: 8px; align-items: end; margin-bottom: 8px; }
.item-index { font-weight: 700; color: var(--muted); padding-bottom: 8px; }
.item-arrow { text-align: center; padding-bottom: 8px; color: #175849; font-weight: 700; }
.item-remove { min-height: 38px; }
.modal-actions { justify-content: flex-end; margin-top: 14px; }
.confirm-lines { display: flex; flex-direction: column; gap: 6px; margin: 8px 0 12px; }
.confirm-line { display: flex; gap: 8px; align-items: flex-start; font-size: 13px; background: #f8faf8; border: 1px solid var(--border); border-radius: 6px; padding: 8px; }
.confirm-result { border-top: 1px solid var(--border); margin-top: 10px; padding-top: 10px; }
.confirm-message { font-size: 13.5px; line-height: 1.7; font-weight: 600; }
.result-list { margin: 8px 0 0; padding-left: 18px; font-size: 12.5px; line-height: 1.7; }
.result-list li { margin-bottom: 6px; }
.outcome-success { color: #166534; }
.outcome-waiting { color: #92400e; }
.outcome-conflict { color: #991b1b; }
.winner-box { margin-top: 4px; padding: 6px 8px; background: #fef2f2; border: 1px dashed #f3c2bd; border-radius: 6px; }
@media (max-width: 760px) {
  .item-row { grid-template-columns: 1fr; }
  .item-index, .item-arrow { display: none; }
}
</style>
