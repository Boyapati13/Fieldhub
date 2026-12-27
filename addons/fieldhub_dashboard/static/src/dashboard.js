import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { Component, onWillStart, proxy, useProps } from "@odoo/owl";

export class FieldHubDashboard extends Component {
    static template = "fieldhub_dashboard.Dashboard";
    props = useProps({ ...standardActionServiceProps });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ data: null });
        onWillStart(async () => {
            this.state.data = await this.orm.call("fieldhub.dashboard", "get_data", []);
        });
    }

    // Line icons drawn here, one per card.
    icon(key) {
        return {
            projects: "M3 21h18M5 21V8l7-5 7 5v13M9 21v-6h6v6",
            overdue: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 7v5l3 3",
            rfi: "M4 5h16v11H9l-5 4zM10 9a2 2 0 1 1 2 2v1M12 14h.01",
            material: "M3 8l9-5 9 5v8l-9 5-9-5zM3 8l9 5 9-5M12 13v8",
            shifts: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4",
            claims: "M6 3h9l3 3v15H6zM9 12l2 2 4-4",
        }[key];
    }

    get greeting() {
        const hour = new Date().getHours();
        return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
    }

    open(resModel, name, domain) {
        this.action.doAction({ type: "ir.actions.act_window", name, res_model: resModel, domain,
                               views: [[false, "list"], [false, "form"]] });
    }

    record(resModel, resId) {
        this.action.doAction({ type: "ir.actions.act_window", res_model: resModel, res_id: resId,
                               views: [[false, "form"]] });
    }

    run(xmlId) {
        this.action.doAction(xmlId);
    }

    money(row) {
        return new Intl.NumberFormat(undefined, { style: "currency", currency: row.currency,
                                                  maximumFractionDigits: 0 }).format(row.value);
    }
}

registry.category("actions").add("fieldhub_dashboard", FieldHubDashboard);
