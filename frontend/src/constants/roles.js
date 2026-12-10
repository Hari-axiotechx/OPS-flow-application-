// Roles that raise requests and see only their own (the "My …" pages).
// A Manager works exactly like a Developer / QA, plus approves Read / Write access requests.
export const REQUESTER_ROLES = ['Developer', 'QA', 'Manager'];
// Roles that can report and see AWS issues.
export const AWS_ISSUE_ROLES = ['Developer', 'QA', 'DevOps', 'Manager'];
// Every role an admin can give a user.
export const ALL_ROLES = ['Developer', 'QA', 'DevOps', 'Manager'];

export const isRequesterRole = (role) => REQUESTER_ROLES.includes(role);
export const canUseAwsIssues = (role) => AWS_ISSUE_ROLES.includes(role);

// Access level that needs a Manager's approval before an admin can act.
export const isWriteAccess = (level) => /write/i.test(String(level || ''));
