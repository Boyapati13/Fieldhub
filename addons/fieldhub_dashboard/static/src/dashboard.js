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
        onWillStart(() => this.load(0));
    }

    async load(projectId) {
        this.state.data = await this.orm.call("fieldhub.dashboard", "get_data", [projectId]);
    }

    get sections() {
        const data = this.state.data;
        return [
            { title: "Waiting for approval", rows: data.approvals, empty: "Nothing is waiting." },
            { title: "Site risks", rows: data.risks, empty: "Nothing overdue or delayed." },
            { title: "Next 14 days", rows: data.upcoming, empty: "Nothing due." },
        ];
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
}

registry.category("actions").add("fieldhub_dashboard", FieldHubDashboard);
