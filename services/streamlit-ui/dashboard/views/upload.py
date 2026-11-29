"""Send invoice files to the agent; the monitor picks them up from the incoming folder."""

import streamlit as st

from dashboard import agent_client


def render() -> None:
    st.title("Add invoices")
    st.write("Files are audited within a few seconds of arriving. You can also copy files into the "
             "`data/incoming` folder on the server, or (in production) email them to the invoice mailbox.")
    files = st.file_uploader("Invoice files", type=["pdf", "docx", "png", "jpg", "jpeg", "tif", "tiff"],
                             accept_multiple_files=True, help="PDF, Word or scanned images, up to 20 MB each.")
    if files and st.button(f"Send {len(files)} file{'s' if len(files) != 1 else ''} for audit", type="primary"):
        for file in files:
            try:
                agent_client.upload(file.name, file.getvalue())
                st.success(f"{file.name}: received.")
            except agent_client.AgentError as exc:
                st.error(f"{file.name}: not accepted. {exc}")
        st.caption("Follow progress on the Invoices page. A file with the same content as one already "
                   "audited is recognised and skipped.")
