import { downloadAgreementDocument, fetchAgreementDocumentUrl } from '../../api/vendorApi'

// The PDF viewer's source for an agreement's issued PDF, or (signed: true) its signed copy.
export function agreementSource(agreement, { signed = false } = {}) {
  const file = signed ? agreement?.signed : agreement?.document
  return {
    key: `${agreement?.id}:${signed ? 'signed' : 'issued'}`,
    label: `${agreement?.reference || 'Agreement'}${signed ? ' (Signed Copy)' : ''}`,
    load: () => fetchAgreementDocumentUrl(agreement.id, { signed }),
    download: () => downloadAgreementDocument(agreement.id, { signed, filename: file?.filename }),
  }
}
