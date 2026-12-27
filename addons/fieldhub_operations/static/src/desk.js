import { Component, proxy, useProps, onMounted, onWillDestroy, useListener } from "@odoo/owl";
import { useSetupAction } from "@web/search/action_hook";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

const priorities = { risk: 0, approval: 1, work: 2 };
const focus = {
    "My work": [], Sales: ["sales", "sales_manager"], Finance: ["finance", "controller", "billing"],
    Purchasing: ["buyer", "procurement"], Inventory: ["stock", "warehouse"],
    Projects: ["projects", "pm", "site", "certify"], People: ["people", "hiring", "leave"],
    Manufacturing: ["factory"], Administration: ["admin"], Support: ["projects"],
};
const flows = {
    Sales: "Opportunity → Quotation → Order → Delivery → Invoice → Payment",
    Finance: "Review documents → Post → Follow up → Register payment → Reconcile",
    Purchasing: "Site request → Approval → Order → Receipt → Bill → Payment",
    Projects: "Plan → Assign → Record progress → Certify → Invoice",
    Inventory: "Reserve → Pick → Verify lots → Transfer → Confirm receipt",
    Support: "Triage → Assign → Respond → Resolve",
    Manufacturing: "Check components → Plan → Produce → Complete",
    People: "Review request → Confirm coverage → Record decision",
};

export class Desk extends Component {
    static template = "fieldhub_operations.Desk";
    props = useProps({ ...standardActionServiceProps });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notice = useService("notification");
        this.dialog = useService("dialog");
        this.s = proxy({ data: null, busy: true, slow: false, error: false, tab: "Today",
            options: { days: 30, company: 0, owner: 0, team: 0 }, query: "", matches: [],
            loading: false, searchError: false, pending: false, menu: false, selected: "",
            batch: [], pins: [], saved: [], recent: [], updated: "", active: 0, night: false });
        const saved = this.props.state;
        if (saved?.filters) {
            Object.assign(this.s.options, saved.filters);
            this.s.tab = saved.tab;
            this.s.selected = saved.selected;
        }
        useSetupAction({
            getLocalState: () => ({filters: {...this.s.options}, tab: this.s.tab, selected: this.s.selected}),
        });
        this.seq = 0;
        this.qseq = 0;
        onMounted(() => this.load());
        onWillDestroy(() => {
            this.seq++;
            this.qseq++;
            clearTimeout(this.timer);
            clearTimeout(this.slowTimer);
        });
        useListener(window, "online", () => this.load());
        useListener(window, "keydown", (e) => {
            if (e.altKey && e.key.toLowerCase() === "k") {
                e.preventDefault();
                document.querySelector(".fh-desk-search")?.focus();
            }
            if (e.key === "Escape") this.resetSearch();
        });
    }

    async load() {
        const seq = ++this.seq;
        this.s.busy = true;
        this.s.error = false;
        this.s.slow = false;
        clearTimeout(this.slowTimer);
        this.slowTimer = setTimeout(() => { this.s.slow = true; }, 3500);
        try {
            const data = await this.orm.call("fieldhub.desk", "overview", [{...this.s.options, recent: this.read("recent", sessionStorage)}]);
            if (seq !== this.seq) return;
            this.s.batch = [];
            this.resetSearch();
            this.s.data = data;
            Object.assign(this.s.options, {company: data.company, team: data.team, owner: data.owner});
            this.key = "fhdesk:" + data.uid + ":" + data.company;
            this.s.pins = this.read("pins");
            this.s.saved = this.read("saved");
            this.s.recent = data.recent;
            this.s.night = this.read("night")[0] === true;
            if (!this.tabs.includes(this.s.tab)) this.s.tab = "Today";
            this.s.updated = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        } catch {
            if (seq === this.seq) {
                this.s.data = null;
                this.s.error = true;
            }
        } finally {
            if (seq === this.seq) {
                clearTimeout(this.slowTimer);
                this.s.busy = false;
            }
        }
    }

    read(key, storage = localStorage) {
        try {
            const value = JSON.parse(storage.getItem(this.key + key) || "[]");
            return Array.isArray(value) ? value : [];
        } catch { return []; }
    }
    save(key, value, storage = localStorage) {
        try { storage.setItem(this.key + key, JSON.stringify(value)); }
        catch { this.notice.add("Browser storage unavailable. Changes last for this visit.", { type: "warning" }); }
    }
    theme() {
        this.s.night = !this.s.night;
        this.save("night", [this.s.night]);
    }
    pin(c) {
        this.s.batch = [];
        const list = this.s.pins;
        this.s.pins = list.includes(c.title) ? list.filter(x => x !== c.title) : [c.title, ...list];
        this.save("pins", this.s.pins);
    }
    saveView() {
        const name = window.prompt("Name this workspace view", this.s.tab);
        if (!name?.trim()) return;
        this.s.saved = [{ name: name.trim(), tab: this.s.tab, options: {...this.s.options} },
            ...this.s.saved.filter(x => x.name !== name.trim())].slice(0,12);
        this.save("saved", this.s.saved);
        this.notice.add("View saved on this device.", { type: "success" });
    }
    applyView(item) {
        this.s.options = {...item.options};
        this.s.tab = item.tab;
        this.s.selected = "";
        this.load();
    }
    forget(item) {
        this.s.saved = this.s.saved.filter(x => x.name !== item.name);
        this.save("saved", this.s.saved);
    }
    change(name, ev) {
        this.resetSearch();
        this.s.options[name] = Number(ev.target.value);
        if (name === "company") this.s.options.team = 0;
        this.s.selected = "";
        this.load();
    }
    get tabs() {
        const cards = this.s.data.cards;
        const areas = Object.keys(focus).filter(area => cards.some(c => c.area === area));
        return ["Today", ...(cards.some(c => c.level === "approval") ? ["Approvals"] : []),
            ...(cards.some(c => c.dated) ? ["Performance"] : []), ...areas, "Pinned"];
    }
    get cards() {
        const tab = this.s.tab;
        return this.s.data.cards.filter(c => {
            if (tab === "Today") return this.s.pins.includes(c.title) ||
                (!c.dated && c.count && !["Internal users","Employee directory","Project margins"].includes(c.title));
            if (tab === "Performance") return c.dated;
            if (tab === "Approvals") return c.level === "approval";
            if (tab === "Pinned") return this.s.pins.includes(c.title);
            return c.area === tab;
        }).sort((a,b) => Number(this.s.pins.includes(b.title)) - Number(this.s.pins.includes(a.title))
            || priorities[a.level] - priorities[b.level] || Number(!!b.count) - Number(!!a.count));
    }
    get selected() { return this.cards.find(c => c.title === this.s.selected) || this.cards[0]; }
    choose(card) {
        this.s.batch = [];
        this.s.selected = card.title;
        if (window.innerWidth <= 920) {
            requestAnimationFrame(() => document.querySelector(".fd-detail")?.scrollIntoView({block:"start"}));
        }
    }
    get flow() { return flows[this.selected?.area] || ""; }
    get creates() { return this.s.data.targets.filter(x => x.create); }
    get subtitle() {
        const roles = this.s.data.roles;
        if (roles.includes("owner")) return "Business overview";
        const managers = ["sales_manager","controller","procurement","warehouse","people","pm"];
        if (roles.includes("admin")) return "System administration";
        if (roles.some(x => managers.includes(x))) return "Team overview";
        return "My work";
    }
    format(c, n) {
        return new Intl.NumberFormat(undefined, c.amount ? { style:"currency", currency:this.s.data.currency,
            maximumFractionDigits: 2 } : {}).format(n);
    }
    select(tab) { this.s.batch = []; this.s.tab = tab; this.s.selected = ""; }
    resetSearch() {
        clearTimeout(this.timer);
        this.qseq++;
        Object.assign(this.s, {query:"", matches:[], loading:false, searchError:false, menu:false, active:0});
    }
    search(ev) {
        this.resetSearch();
        const q = this.s.query = ev.target.value;
        if (q.trim().length < 2) return;
        const seq = ++this.qseq;
        this.s.loading = true;
        this.timer = setTimeout(async () => {
            try {
                const rows = await this.orm.call("fieldhub.desk", "find", [q, this.s.data.company]);
                if (seq === this.qseq) this.s.matches = rows;
            } catch { if (seq === this.qseq) this.s.searchError = true; }
            finally { if (seq === this.qseq) this.s.loading = false; }
        }, 240);
    }
    keydown(ev) {
        const rows = this.s.matches;
        if (!rows.length) return;
        if (ev.key === "Enter") this.record(rows[this.s.active]);
        if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
            ev.preventDefault();
            this.s.active = (this.s.active + (ev.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length;
            document.querySelectorAll(".fh-results button")[this.s.active]?.scrollIntoView({block:"nearest"});
        }
    }
    launch(model, views, params = {}) {
        this.resetSearch();
        return this.action.doAction({type:"ir.actions.act_window", res_model:model, views,
            context:{default_company_id:this.s.data.company}, ...params},
            {onClose: () => this.load()});
    }
    record(row) {
        const list = [{model:row.model, id:row.id, name:row.name}, ...this.s.recent.filter(x =>
            x.model !== row.model || x.id !== row.id)].slice(0,5);
        // Keep record names in memory only. Persist IDs for this tab, never business data.
        this.s.recent = list;
        this.save("recent", list.map(({model,id}) => ({model,id})), sessionStorage);
        return this.launch(row.model, [[false,"form"]], {res_id:row.id, target:"new", name:row.name || "Record"});
    }
    create(t) {
        return this.launch(t.model, [[false,"form"]], {name:"New " + t.label.toLowerCase(), target:"new",
            context:{...t.defaults,default_company_id:this.s.data.company}});
    }
    list(c, report = false) {
        const views = report ? [[false,"pivot"],[false,"graph"],[false,"list"],[false,"form"]] :
            [[false,"list"],[false,"form"]];
        if (c.listView) views.find(([id, type]) => type === "list")[0] = c.listView;
        return this.launch(c.model, views, {name:c.title, domain:c.domain, context:{...c.context},
            search_view_id: c.searchView ? [c.searchView, "Search"] : false});
    }
    toggleRow(id) {
        this.s.batch = this.s.batch.includes(id) ? this.s.batch.filter(n => n !== id) : [...this.s.batch, id];
    }
    get checkedRows() {
        return this.selected?.records.filter(r => this.s.batch.includes(r.id)).map(r => r.id) || [];
    }
    schedule(item, r) {
        const ids = r ? [r.id] : this.checkedRows;
        if (!ids.length) return;
        return this.launch("mail.activity.schedule", [[false,"form"]], {
            target:"new", name:"Schedule follow-up",
            context:{active_model:item.model, active_ids:ids, active_id:ids[0],
                default_res_model:item.model, default_company_id:this.s.data.company}
        });
    }
    activities() {
        return this.launch("mail.activity", [[false,"list"],[false,"form"]], {name:"My activities",
            domain:[["user_id","=",this.s.data.uid]]});
    }
    editActivity(a) {
        return this.launch("mail.activity", [[false,"form"]], {name:"Update activity",res_id:a.id,target:"new"});
    }
    finish(a) {
        this.dialog.add(ConfirmationDialog, {title:"Complete activity?", body:a.summary + " — " + a.name,
            confirmLabel:"Mark done", confirm: () => this.update(a, "done")});
    }
    async update(a, op) {
        if (this.s.pending) return;
        this.s.pending = true;
        try {
            await this.orm.call("fieldhub.desk", "activity", [a.id, op, a.version]);
            this.notice.add(op === "done" ? "Activity completed." : "Moved to tomorrow.", {type:"success"});
            await this.load();
        } catch {
            this.notice.add("Unable to update this activity. Refresh and check your access.", {type:"warning"});
        } finally { this.s.pending = false; }
    }
}
registry.category("actions").add("fieldhub.workspace", Desk);
